from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import WebSocket

from backend.db import db
from backend.models import ActivityEvent, utc_now_iso

logger = logging.getLogger(__name__)

EventHook = Callable[[dict[str, Any]], Awaitable[None]]


class EventBus:
    """Broadcasts structured backend events to WebSocket clients, Telegram, and active Voice sessions."""

    def __init__(self) -> None:
        self._ws_clients: set[WebSocket] = set()
        self._hooks: list[EventHook] = []

    def register_hook(self, hook: EventHook) -> None:
        self._hooks.append(hook)

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._ws_clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._ws_clients.discard(ws)

    async def publish(
        self,
        event_type: str,
        *,
        title: str = "",
        detail: str = "",
        payload: dict[str, Any] | None = None,
        run_id: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        payload_dict = payload or {}
        if persist:
            activity: ActivityEvent = await db.add_activity(
                type=event_type,
                title=title or event_type,
                detail=detail,
                payload=payload_dict,
                run_id=run_id,
            )
            envelope: dict[str, Any] = {
                "id": activity.id,
                "run_id": run_id,
                "type": event_type,
                "title": activity.title,
                "detail": activity.detail,
                "payload": payload_dict,
                "created_at": activity.created_at,
            }
        else:
            envelope = {
                "id": None,
                "run_id": run_id,
                "type": event_type,
                "title": title or event_type,
                "detail": detail,
                "payload": payload_dict,
                "created_at": utc_now_iso(),
            }

        dead: list[WebSocket] = []
        for ws in list(self._ws_clients):
            try:
                await ws.send_json(envelope)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ws_clients.discard(ws)

        for hook in list(self._hooks):
            try:
                asyncio.create_task(hook(envelope))
            except Exception:
                logger.exception("Event hook failed")

        return envelope


event_bus = EventBus()
