from __future__ import annotations

from typing import Any

from backend.agent_runner import agent_runner
from backend.db import db
from backend.events import event_bus


async def trigger_sell_item(
    *,
    image_paths: list[str],
    image_urls: list[str],
    note: str = "Help me sell this",
    channel: str = "web",
) -> tuple[dict[str, Any], str]:
    item = await db.create_item(
        title="Identifying item...",
        description="",
        image_urls=image_urls,
        image_paths=image_paths,
        status="researching",
    )
    await event_bus.publish(
        "item.created",
        title="New item received for selling",
        detail=note,
        payload={"item": item.model_dump()},
    )
    chat_msg = await db.add_chat_message(
        role="user",
        channel=channel,
        text=note,
        image_urls=image_urls,
    )
    await event_bus.publish(
        "chat.message",
        title="Owner uploaded item to sell",
        detail=note,
        payload={"message": chat_msg.model_dump()},
        persist=False,
    )

    prompt = (
        f"Workflow 1 (Sell Item from Photos).\n"
        f"item_id: {item.id}\n"
        f"Owner note: {note}\n\n"
        "Inspect the attached photo(s), identify the exact item & condition, search the web for real "
        "secondhand comps in SGD, calculate list_price / target_price / floor_price (honoring any "
        "owner constraints in the note), call `memory_save_research`, publish via `marketplace_create_listing`, "
        "and call `owner_notify` with a concise summary."
    )
    run_id = agent_runner.enqueue(
        kind="sell_item",
        summary=f"Researching & listing item ({item.id})",
        prompt=prompt,
        image_paths=image_paths,
        scope_key=item.id,
        post_to_chat_channel=channel,
    )
    return item.model_dump(), run_id


async def trigger_buyer_message(
    *,
    item_id: str,
    buyer_name: str,
    buyer_handle: str | None,
    text: str,
    offer_price: float | None = None,
    thread_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    item = await db.get_item(item_id)
    if not item:
        raise ValueError(f"Item {item_id} not found")

    thread = await db.get_or_create_thread(
        item_id=item_id,
        buyer_name=buyer_name,
        buyer_handle=buyer_handle,
        thread_id=thread_id,
    )
    msg = await db.add_buyer_message(
        thread_id=thread.id,
        sender="buyer",
        text=text,
        offer_price=offer_price,
    )
    hydrated = await db.get_thread(thread.id)

    await event_bus.publish(
        "message.new",
        title=f"Buyer message from {buyer_name}",
        detail=f"{text}" + (f" [Offer: {item.currency} {offer_price:.0f}]" if offer_price else ""),
        payload={
            "thread_id": thread.id,
            "item_id": item_id,
            "message": msg.model_dump(),
        },
    )
    if hydrated:
        await event_bus.publish(
            "thread.updated",
            title=f"New message from {buyer_name}",
            payload={"thread": hydrated.model_dump()},
            persist=False,
        )

    offer_line = f"Explicit offer price: {offer_price}\n" if offer_price is not None else ""
    prompt = (
        f"Workflow 2 (Incoming Buyer Message).\n"
        f"item_id: {item_id}\n"
        f"thread_id: {thread.id}\n"
        f"buyer_name: {buyer_name}\n"
        f"{offer_line}"
        f"Latest buyer message: {text}\n\n"
        "First call `memory_get_item` and `marketplace_get_thread`. Follow the selling skill rules: "
        "handle lowballs autonomously, escalate near-floor offers via `owner_request_approval` (checking "
        "`calendar_get_pickup_slots` first to see if pickup can be batched!), and for acceptable offers "
        "check `calendar_get_pickup_slots` (prioritizing `recommended_batched_slots`!), book on Google Calendar "
        "once time & price are agreed, and reply naturally via `marketplace_reply_to_buyer`."
    )
    run_id = agent_runner.enqueue(
        kind="buyer_message",
        summary=f"Negotiating with {buyer_name} on {item.title}",
        prompt=prompt,
        scope_key=item_id,
    )
    return (hydrated or thread).model_dump(), msg.model_dump(), run_id


async def trigger_resolve_escalation(
    *,
    escalation_id: str,
    decision: str,
    note: str | None = None,
) -> tuple[dict[str, Any], str]:
    esc = await db.resolve_escalation(escalation_id, decision=decision, note=note)
    if not esc:
        raise ValueError(f"Escalation {escalation_id} not found")

    await event_bus.publish(
        "escalation.resolved",
        title=f"Owner decided: {decision}",
        detail=note or esc.title,
        payload={"escalation": esc.model_dump()},
    )

    prompt = (
        f"Workflow 3 (Owner Resolved Escalation).\n"
        f"escalation_id: {esc.id}\n"
        f"kind: {esc.kind}\n"
        f"item_id: {esc.item_id or ''}\n"
        f"thread_id: {esc.thread_id or ''}\n"
        f"Original escalation: {esc.title} — {esc.summary}\n"
        f"Owner decision: {decision}\n"
        f"Owner note: {note or '(none)'}\n\n"
        "Fetch the latest item and thread state via MCP tools and execute the owner's decision now "
        "(accept offer, book/propose batched Google Calendar pickup, send buyer reply, or resume paused action)."
    )
    run_id = agent_runner.enqueue(
        kind="resolve_escalation",
        summary=f"Executing '{decision}' for {esc.title}",
        prompt=prompt,
        scope_key=esc.item_id or esc.id,
    )
    return esc.model_dump(), run_id


async def trigger_owner_chat(
    *,
    text: str,
    channel: str = "web",
    image_paths: list[str] | None = None,
    image_urls: list[str] | None = None,
) -> tuple[dict[str, Any], str]:
    msg = await db.add_chat_message(
        role="user",
        channel=channel,
        text=text,
        image_urls=image_urls or [],
    )
    await event_bus.publish(
        "chat.message",
        title="Owner message",
        detail=text[:180],
        payload={"message": msg.model_dump()},
        persist=False,
    )

    prompt = (
        f"Owner message (via {channel}): {text}\n\n"
        "Use `memory_get_inventory`, `marketplace_list_threads`, and `calendar_get_pickup_slots` as needed "
        "to answer accurately or carry out the owner's instruction."
    )
    run_id = agent_runner.enqueue(
        kind="owner_chat",
        summary=f"Handling owner request ({channel})",
        prompt=prompt,
        image_paths=image_paths or [],
        scope_key="owner_chat",
        post_to_chat_channel=channel,
    )
    return msg.model_dump(), run_id
