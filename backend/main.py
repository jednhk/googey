from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.agent_runner import agent_runner
from backend.calendar_service import calendar_service
from backend.config import ROOT_DIR, UPLOADS_DIR, settings
from backend.db import db, new_id
from backend.events import event_bus
from backend.mcp_server import build_mcp_asgi_app, mcp_server
from backend.models import (
    BuyerMessageRequest,
    DashboardState,
    OwnerChatRequest,
    ResolveEscalationRequest,
    UpdateSettingsRequest,
)
from backend.telegram_bot import telegram_bridge
from backend.voice_bridge import voice_bridge
from backend.workflows import (
    trigger_buyer_message,
    trigger_owner_chat,
    trigger_resolve_escalation,
    trigger_sell_item,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

mcp_asgi_app = build_mcp_asgi_app()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    await db.init()
    await telegram_bridge.start()
    async with mcp_server.session_manager.run():
        logger.info(
            "Googey backend ready on http://%s:%d (marketplace=%s, calendar=%s, telegram=%s)",
            settings.host,
            settings.port,
            settings.marketplace_mode,
            calendar_service.is_connected(),
            telegram_bridge.is_connected(),
        )
        yield
    await telegram_bridge.stop()


app = FastAPI(
    title="Googey Personal Proxy API",
    version="0.1.0",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static uploads (MCP is mounted at `/` at the bottom so `/mcp` has zero 307 redirect)
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


# ---------------------------------------------------------------------------
# Health & Full Dashboard State
# ---------------------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "marketplace_mode": settings.marketplace_mode,
        "calendar_connected": calendar_service.is_connected(),
        "telegram_connected": telegram_bridge.is_connected(),
        "mcp_public_url": settings.mcp_public_url,
    }


@app.get("/api/state", response_model=DashboardState)
async def get_state() -> DashboardState:
    return DashboardState(
        marketplace_mode=settings.marketplace_mode,
        calendar_connected=calendar_service.is_connected(),
        telegram_connected=telegram_bridge.is_connected(),
        mcp_public_url=settings.mcp_public_url,
        items=await db.list_items(),
        threads=await db.list_threads(),
        escalations=await db.list_escalations(),
        pickups=await db.list_pickups(),
        chat_history=await db.list_chat_history(),
        activity=await db.list_activity(),
        active_runs=agent_runner.get_active_runs(),
    )


# ---------------------------------------------------------------------------
# Selling & Owner Chat
# ---------------------------------------------------------------------------


@app.post("/api/items/sell", status_code=202)
async def sell_item(
    files: list[UploadFile] = File(...),
    note: str = Form(default="Help me sell this"),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one image.")

    image_paths: list[str] = []
    image_urls: list[str] = []
    for f in files:
        suffix = Path(f.filename or "photo.jpg").suffix.lower() or ".jpg"
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = ".jpg"
        fname = f"{new_id('img')}{suffix}"
        dest = Path(UPLOADS_DIR) / fname
        dest.write_bytes(await f.read())
        image_paths.append(str(dest))
        image_urls.append(f"/uploads/{fname}")

    item, run_id = await trigger_sell_item(
        image_paths=image_paths,
        image_urls=image_urls,
        note=note,
        channel="web",
    )
    return {"item": item, "run_id": run_id}


@app.post("/api/chat", status_code=202)
async def owner_chat(req: OwnerChatRequest) -> dict[str, Any]:
    msg, run_id = await trigger_owner_chat(text=req.text, channel=req.channel)
    return {"message": msg, "run_id": run_id}


# ---------------------------------------------------------------------------
# Escalations
# ---------------------------------------------------------------------------


@app.post("/api/escalations/{escalation_id}/resolve")
async def resolve_escalation(
    escalation_id: str, req: ResolveEscalationRequest
) -> dict[str, Any]:
    try:
        esc, run_id = await trigger_resolve_escalation(
            escalation_id=escalation_id,
            decision=req.decision,
            note=req.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"escalation": esc, "run_id": run_id}


# ---------------------------------------------------------------------------
# Marketplace / Buyer Simulator
# ---------------------------------------------------------------------------


@app.get("/api/marketplace/listings")
async def marketplace_listings() -> dict[str, Any]:
    items = await db.list_items()
    active = [i.model_dump() for i in items if i.status in {"listed", "negotiating", "reserved", "sold"}]
    return {"listings": active}


@app.post("/api/marketplace/listings/{item_id}/message", status_code=202)
async def marketplace_buyer_message(
    item_id: str, req: BuyerMessageRequest
) -> dict[str, Any]:
    try:
        thread, msg, run_id = await trigger_buyer_message(
            item_id=item_id,
            buyer_name=req.buyer_name,
            buyer_handle=req.buyer_handle,
            text=req.text,
            offer_price=req.offer_price,
            thread_id=req.thread_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"thread": thread, "message": msg, "run_id": run_id}


# ---------------------------------------------------------------------------
# Calendar, Settings, Demo Reset
# ---------------------------------------------------------------------------


@app.get("/api/calendar/slots")
async def get_calendar_slots(days: int = 5, duration_minutes: int = 15) -> dict[str, Any]:
    return await calendar_service.get_pickup_slots(
        days_ahead=days, duration_minutes=duration_minutes
    )


@app.patch("/api/settings")
async def update_settings(req: UpdateSettingsRequest) -> dict[str, Any]:
    if req.marketplace_mode is not None:
        settings.marketplace_mode = req.marketplace_mode
    if req.mcp_public_url is not None:
        settings.mcp_public_url = req.mcp_public_url
    if req.default_pickup_location is not None:
        settings.default_pickup_location = req.default_pickup_location
    return await health()


@app.post("/api/demo/reset")
async def reset_demo() -> dict[str, Any]:
    await db.reset_demo_data()
    await event_bus.publish("state.reset", title="Demo state reset", persist=False)
    return {"ok": True}


# ---------------------------------------------------------------------------
# WebSockets: Live Events & Gemini 4 Live Voice Bridge
# ---------------------------------------------------------------------------


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket) -> None:
    await event_bus.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        event_bus.disconnect(ws)


@app.websocket("/ws/voice")
async def ws_voice(ws: WebSocket) -> None:
    await voice_bridge.handle_websocket(ws)


# Serve built frontend SPA on `/` and `/assets/*` without interfering with `/mcp`
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


@app.get("/")
async def serve_frontend_index():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(
        {"ok": True, "service": "googey", "hint": "Frontend not built yet. Run `npm run build` in frontend/."}
    )


@app.get("/assets/{asset_path:path}")
async def serve_frontend_asset(asset_path: str):
    assets_root = (FRONTEND_DIST / "assets").resolve()
    target = (assets_root / asset_path).resolve()
    if target.is_file() and target.is_relative_to(assets_root):
        return FileResponse(target)
    raise HTTPException(status_code=404, detail="Asset not found")


@app.get("/favicon.svg")
async def serve_favicon():
    fav = FRONTEND_DIST / "favicon.svg"
    if fav.is_file():
        return FileResponse(fav, media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Not found")


# Mount Streamable HTTP MCP app at `/` last so `/mcp` serves directly without 307 redirects
app.mount("/", mcp_asgi_app)
