from __future__ import annotations

import json
import logging
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.calendar_service import calendar_service
from backend.config import settings
from backend.db import db
from backend.events import event_bus
from backend.marketplace import get_marketplace_adapter
from backend.marketplace.base import HumanActionRequiredError

logger = logging.getLogger(__name__)


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Verifies the Authorization: Bearer <MCP_AUTH_TOKEN> header injected by Managed Agents Credentials."""

    async def dispatch(self, request: Request, call_next):
        if request.url.path.rstrip("/") == "/mcp":
            expected = settings.mcp_auth_token
            if expected:
                auth = request.headers.get("authorization", "")
                if auth != f"Bearer {expected}":
                    return JSONResponse({"error": "Unauthorized MCP request"}, status_code=401)
        return await call_next(request)


mcp_server = MCPServer(
    name="googey",
    instructions=(
        "Tools for Jed's personal proxy: inventory memory, Carousell marketplace actions, "
        "Google Calendar pickup scheduling (with batching), and owner escalation pings."
    ),
)


# ---------------------------------------------------------------------------
# Memory & Pricing Research Tools
# ---------------------------------------------------------------------------


@mcp_server.tool()
async def memory_get_inventory() -> str:
    """List all tracked items in inventory with their pricing strategy, status, and active thread counts."""
    items = await db.list_items()
    threads = await db.list_threads()
    by_item: dict[str, int] = {}
    for t in threads:
        by_item[t.item_id] = by_item.get(t.item_id, 0) + 1

    result = []
    for item in items:
        d = item.model_dump()
        d["thread_count"] = by_item.get(item.id, 0)
        result.append(d)
    return json.dumps({"items": result}, indent=2)


@mcp_server.tool()
async def memory_get_item(item_id: str) -> str:
    """Get full details for a single item including researched price comps, floor price, and buyer threads."""
    item = await db.get_item(item_id)
    if not item:
        return json.dumps({"error": f"Item {item_id} not found"})
    threads = await db.list_threads(item_id=item_id)
    return json.dumps(
        {
            "item": item.model_dump(),
            "threads": [t.model_dump() for t in threads],
        },
        indent=2,
    )


@mcp_server.tool()
async def memory_save_research(
    item_id: str,
    title: str,
    category: str,
    condition: str,
    description: str,
    list_price: float,
    target_price: float,
    floor_price: float,
    negotiation_notes: str,
    comps: list[dict[str, Any]],
    currency: str = "SGD",
) -> str:
    """
    Save market research and pricing strategy for an item after identifying it from photos and searching comps.
    Each entry in `comps` should have: source, title, price, currency (optional), url (optional), condition (optional).
    """
    item = await db.update_item(
        item_id,
        title=title,
        category=category,
        condition=condition,
        description=description,
        list_price=list_price,
        target_price=target_price,
        floor_price=floor_price,
        negotiation_notes=negotiation_notes,
        comps=comps,
        currency=currency,
    )
    if not item:
        return json.dumps({"error": f"Item {item_id} not found"})

    await event_bus.publish(
        "item.updated",
        title=f"Pricing researched: {item.title}",
        detail=f"List {currency} {list_price:.0f} | Target {target_price:.0f} | Floor {floor_price:.0f} ({len(comps)} comps)",
        payload={"item": item.model_dump()},
    )
    return json.dumps({"saved": True, "item": item.model_dump()}, indent=2)


# ---------------------------------------------------------------------------
# Marketplace Tools (Carousell Simulator or Local Visible-Chrome Carousell)
# ---------------------------------------------------------------------------


@mcp_server.tool()
async def marketplace_create_listing(
    item_id: str,
    title: str,
    description: str,
    price: float,
    condition: str,
    category: str,
) -> str:
    """Publish an item listing on Carousell using the photos already uploaded for `item_id`."""
    item = await db.get_item(item_id)
    if not item:
        return json.dumps({"error": f"Item {item_id} not found"})

    adapter = get_marketplace_adapter()
    try:
        res = await adapter.create_listing(
            item_id=item_id,
            title=title,
            description=description,
            price=price,
            condition=condition,
            category=category,
            image_paths=item.image_paths,
        )
        return json.dumps(res, indent=2)
    except HumanActionRequiredError as err:
        return json.dumps(
            {
                "status": "paused_for_human",
                "reason": str(err),
                "instruction": "Owner has been pinged to complete login/CAPTCHA in Chrome. Stop and wait for Resume.",
            }
        )


@mcp_server.tool()
async def marketplace_list_threads(item_id: str = "") -> str:
    """List buyer conversation threads (optionally filtered by `item_id`)."""
    adapter = get_marketplace_adapter()
    threads = await adapter.list_threads(item_id=item_id or None)
    return json.dumps({"threads": threads}, indent=2)


@mcp_server.tool()
async def marketplace_get_thread(thread_id: str) -> str:
    """Get a full buyer conversation thread including all messages and latest offer."""
    adapter = get_marketplace_adapter()
    thread = await adapter.get_thread(thread_id)
    if not thread:
        return json.dumps({"error": f"Thread {thread_id} not found"})
    return json.dumps({"thread": thread}, indent=2)


@mcp_server.tool()
async def marketplace_reply_to_buyer(thread_id: str, text: str) -> str:
    """Send a chat message to the buyer on `thread_id` (act as the seller, natural and concise)."""
    adapter = get_marketplace_adapter()
    try:
        res = await adapter.reply_to_buyer(thread_id=thread_id, text=text)
        return json.dumps(res, indent=2)
    except HumanActionRequiredError as err:
        return json.dumps(
            {
                "status": "paused_for_human",
                "reason": str(err),
                "instruction": "Owner has been pinged to complete login/CAPTCHA in Chrome. Stop and wait.",
            }
        )


@mcp_server.tool()
async def marketplace_accept_offer(thread_id: str, agreed_price: float) -> str:
    """Accept a buyer's offer and reserve the item for them at `agreed_price`."""
    adapter = get_marketplace_adapter()
    res = await adapter.accept_offer(thread_id=thread_id, agreed_price=agreed_price)
    return json.dumps(res, indent=2)


# ---------------------------------------------------------------------------
# Google Calendar & Pickup Batching Tools
# ---------------------------------------------------------------------------


@mcp_server.tool()
async def calendar_get_pickup_slots(days_ahead: int = 5, duration_minutes: int = 15) -> str:
    """
    Check the owner's real Google Calendar for busy events and free pickup slots.
    ALWAYS check `recommended_batched_slots` first — these are immediately adjacent to another
    buyer's pickup so the owner can handle multiple buyers in one trip!
    """
    slots = await calendar_service.get_pickup_slots(
        days_ahead=days_ahead,
        duration_minutes=duration_minutes,
    )
    return json.dumps(slots, indent=2)


@mcp_server.tool()
async def calendar_book_pickup(
    item_id: str,
    thread_id: str,
    buyer_name: str,
    agreed_price: float,
    start_time: str,
    duration_minutes: int = 15,
    location: str = "",
    batched_with_pickup_id: str = "",
) -> str:
    """
    Book a confirmed meetup/pickup on the owner's real Google Calendar.
    `start_time` must be ISO-8601 with timezone offset (e.g. from `calendar_get_pickup_slots`).
    """
    pickup = await calendar_service.book_pickup(
        item_id=item_id,
        thread_id=thread_id,
        buyer_name=buyer_name,
        agreed_price=agreed_price,
        start_time=start_time,
        duration_minutes=duration_minutes,
        location=location or None,
        batched_with_pickup_id=batched_with_pickup_id or None,
    )
    return json.dumps({"booked": True, "pickup": pickup}, indent=2)


# ---------------------------------------------------------------------------
# Owner Pings & Escalations (Telegram + Web UI + Active Voice Session)
# ---------------------------------------------------------------------------


@mcp_server.tool()
async def owner_notify(title: str, message: str, item_id: str = "", thread_id: str = "") -> str:
    """Send a non-blocking heads-up notification to the owner (Telegram + Web UI)."""
    await event_bus.publish(
        "owner.notification",
        title=title,
        detail=message,
        payload={"item_id": item_id or None, "thread_id": thread_id or None, "message": message},
    )
    return json.dumps({"notified": True})


@mcp_server.tool()
async def owner_request_approval(
    title: str,
    summary: str,
    kind: str = "below_floor_offer",
    item_id: str = "",
    thread_id: str = "",
    recommended_action: str = "",
    options: list[str] | None = None,
) -> str:
    """
    Escalate to the owner for a decision (e.g., offer slightly below floor price, unusual delivery request,
    or ambiguous instruction). Pings Telegram with inline buttons, shows an approval card in the Web UI,
    and announces in any active voice session.
    Valid `kind`: below_floor_offer | ambiguous_request | schedule_conflict | approval | info
    """
    esc = await db.create_escalation(
        item_id=item_id or None,
        thread_id=thread_id or None,
        kind=kind,
        title=title,
        summary=summary,
        recommended_action=recommended_action,
        options=options or ["Approve", "Counter", "Decline"],
    )
    if thread_id:
        await db.update_thread(thread_id, status="escalated")
        thr = await db.get_thread(thread_id)
        if thr:
            await event_bus.publish(
                "thread.updated",
                title=f"Escalated: {thr.buyer_name}",
                payload={"thread": thr.model_dump()},
                persist=False,
            )

    await event_bus.publish(
        "escalation.created",
        title=esc.title,
        detail=esc.summary,
        payload={"escalation": esc.model_dump()},
    )
    return json.dumps({"escalation": esc.model_dump(), "status": "awaiting_owner"}, indent=2)


def build_mcp_asgi_app():
    """Returns the Starlette ASGI app serving Streamable HTTP at `/mcp` (no 307 redirect)."""
    app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    app.add_middleware(BearerAuthMiddleware)
    return app
