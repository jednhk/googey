from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from backend.config import settings
from backend.db import db
from backend.events import event_bus

logger = logging.getLogger(__name__)

CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar"]


class CalendarService:
    """
    Real Google Calendar integration (via OAuth2 refresh token saved by `scripts/setup_google_calendar.py`)
    with smart pickup-batching detection. Falls back gracefully to local schedule if not yet linked.
    """

    def _load_credentials(self) -> Credentials | None:
        token_path = Path(settings.google_token_file)
        env_token = os.environ.get("GOOGLE_CALENDAR_TOKEN_JSON", "").strip()
        try:
            creds: Credentials | None = None
            if token_path.exists():
                creds = Credentials.from_authorized_user_file(str(token_path), CALENDAR_SCOPES)
            elif env_token:
                creds = Credentials.from_authorized_user_info(json.loads(env_token), CALENDAR_SCOPES)
            else:
                return None

            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                if token_path.exists() or not env_token:
                    token_path.parent.mkdir(parents=True, exist_ok=True)
                    token_path.write_text(creds.to_json(), encoding="utf-8")
            return creds if creds and creds.valid else None
        except Exception:
            logger.exception("Failed to load Google Calendar credentials")
            return None

    def is_connected(self) -> bool:
        return self._load_credentials() is not None

    def _build_service(self):
        creds = self._load_credentials()
        if not creds:
            return None
        return build("calendar", "v3", credentials=creds, cache_discovery=False)

    async def get_pickup_slots(
        self,
        *,
        days_ahead: int = 5,
        duration_minutes: int = 15,
    ) -> dict[str, Any]:
        tz = ZoneInfo(settings.default_timezone)
        now = datetime.now(tz).replace(second=0, microsecond=0)
        end_window = now + timedelta(days=days_ahead)

        busy_blocks: list[tuple[datetime, datetime, str]] = []
        source = "local_fallback"

        service = self._build_service()
        if service is not None:
            source = "google_calendar"
            try:
                events_res = (
                    service.events()
                    .list(
                        calendarId=settings.google_calendar_id,
                        timeMin=now.isoformat(),
                        timeMax=end_window.isoformat(),
                        singleEvents=True,
                        orderBy="startTime",
                    )
                    .execute()
                )
                for ev in events_res.get("items", []):
                    start_raw = ev.get("start", {}).get("dateTime")
                    end_raw = ev.get("end", {}).get("dateTime")
                    if not start_raw or not end_raw:
                        continue
                    s_dt = datetime.fromisoformat(start_raw).astimezone(tz)
                    e_dt = datetime.fromisoformat(end_raw).astimezone(tz)
                    busy_blocks.append((s_dt, e_dt, ev.get("summary", "Busy")))
            except Exception:
                logger.exception("Google Calendar query failed; falling back to local schedule")
                source = "local_fallback"

        # Existing pickups stored in SQLite (used for conflict avoidance AND batching!)
        existing_pickups = await db.list_pickups()
        pickup_windows: list[tuple[datetime, datetime, str, str]] = []
        for p in existing_pickups:
            if p.status != "scheduled":
                continue
            try:
                ps = datetime.fromisoformat(p.start_time).astimezone(tz)
                pe = datetime.fromisoformat(p.end_time).astimezone(tz)
                pickup_windows.append((ps, pe, p.id, p.buyer_name))
                busy_blocks.append((ps, pe, f"Pickup: {p.buyer_name}"))
            except Exception:
                continue

        def overlaps_busy(cand_s: datetime, cand_e: datetime) -> bool:
            for bs, be, _ in busy_blocks:
                if cand_s < be and cand_e > bs:
                    return True
            return False

        # Generate candidate pickup slots (10:00–21:00 local time, 15-min increments on :00/:15/:30/:45)
        slots: list[dict[str, Any]] = []
        batched_slots: list[dict[str, Any]] = []

        # 1. Prioritize slots immediately before or after an existing pickup (batching!)
        for ps, pe, pid, bname in pickup_windows:
            for cand_s in [ps - timedelta(minutes=duration_minutes), pe]:
                cand_e = cand_s + timedelta(minutes=duration_minutes)
                if cand_s > now + timedelta(minutes=15) and not overlaps_busy(cand_s, cand_e):
                    slot = {
                        "start_time": cand_s.isoformat(),
                        "end_time": cand_e.isoformat(),
                        "label": cand_s.strftime("%a %b %d, %I:%M %p"),
                        "batched_candidate": True,
                        "batched_with_pickup_id": pid,
                        "batched_note": f"Back-to-back with {bname}'s pickup",
                    }
                    batched_slots.append(slot)

        # 2. General convenient slots (preferring evening 18:00-20:30 and weekend daytime)
        for day_offset in range(days_ahead):
            day = (now + timedelta(days=day_offset)).date()
            is_weekend = day.weekday() >= 5
            candidate_hours = (
                [(11, 0), (14, 0), (16, 0), (18, 30), (19, 30)]
                if is_weekend
                else [(12, 30), (18, 15), (18, 45), (19, 15), (19, 45), (20, 15)]
            )
            for hh, mm in candidate_hours:
                cand_s = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
                cand_e = cand_s + timedelta(minutes=duration_minutes)
                if cand_s <= now + timedelta(minutes=30):
                    continue
                if overlaps_busy(cand_s, cand_e):
                    continue
                slots.append(
                    {
                        "start_time": cand_s.isoformat(),
                        "end_time": cand_e.isoformat(),
                        "label": cand_s.strftime("%a %b %d, %I:%M %p"),
                        "batched_candidate": False,
                        "batched_with_pickup_id": None,
                        "batched_note": "",
                    }
                )

        return {
            "source": source,
            "timezone": settings.default_timezone,
            "busy_events": [
                {
                    "start_time": bs.isoformat(),
                    "end_time": be.isoformat(),
                    "summary": title,
                }
                for bs, be, title in busy_blocks[:25]
            ],
            "recommended_batched_slots": batched_slots[:6],
            "free_slots": slots[:12],
        }

    async def book_pickup(
        self,
        *,
        item_id: str,
        thread_id: str,
        buyer_name: str,
        agreed_price: float | None,
        start_time: str,
        duration_minutes: int = 15,
        location: str | None = None,
        batched_with_pickup_id: str | None = None,
    ) -> dict[str, Any]:
        tz = ZoneInfo(settings.default_timezone)
        start_dt = datetime.fromisoformat(start_time)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=tz)
        end_dt = start_dt + timedelta(minutes=duration_minutes)

        item = await db.get_item(item_id)
        item_title = item.title if item else item_id
        loc = location or settings.default_pickup_location

        # Auto-detect batching if caller didn't explicitly pass batched_with_pickup_id
        if not batched_with_pickup_id:
            for existing in await db.list_pickups():
                if existing.status != "scheduled":
                    continue
                try:
                    ex_s = datetime.fromisoformat(existing.start_time).astimezone(tz)
                    if abs((start_dt.astimezone(tz) - ex_s).total_seconds()) <= 3600:
                        batched_with_pickup_id = existing.id
                        break
                except Exception:
                    continue

        cal_event_id: str | None = None
        cal_html_link: str | None = None
        service = self._build_service()
        if service is not None:
            price_str = f" ({item.currency if item else 'SGD'} {agreed_price:.0f})" if agreed_price else ""
            event_body = {
                "summary": f"Carousell Pickup: {item_title} — {buyer_name}{price_str}",
                "location": loc,
                "description": (
                    f"Booked automatically by Googey Personal Proxy.\n"
                    f"Buyer: {buyer_name}\n"
                    f"Item: {item_title} ({item_id})\n"
                    f"Agreed price: {agreed_price}\n"
                    f"Thread: {thread_id}"
                ),
                "start": {
                    "dateTime": start_dt.isoformat(),
                    "timeZone": settings.default_timezone,
                },
                "end": {
                    "dateTime": end_dt.isoformat(),
                    "timeZone": settings.default_timezone,
                },
            }
            try:
                created = (
                    service.events()
                    .insert(calendarId=settings.google_calendar_id, body=event_body)
                    .execute()
                )
                cal_event_id = created.get("id")
                cal_html_link = created.get("htmlLink")
            except Exception:
                logger.exception("Failed to insert Google Calendar event")

        pickup = await db.create_pickup(
            item_id=item_id,
            thread_id=thread_id,
            buyer_name=buyer_name,
            agreed_price=agreed_price,
            start_time=start_dt.isoformat(),
            end_time=end_dt.isoformat(),
            location=loc,
            calendar_event_id=cal_event_id,
            calendar_html_link=cal_html_link,
            batched_with_pickup_id=batched_with_pickup_id,
        )
        await db.update_thread(thread_id, status="scheduled", agreed_price=agreed_price)
        await db.update_item(item_id, status="reserved")

        batch_note = " (batched back-to-back!)" if batched_with_pickup_id else ""
        await event_bus.publish(
            "pickup.booked",
            title=f"Pickup booked: {buyer_name}{batch_note}",
            detail=f"{item_title} at {start_dt.strftime('%a %b %d, %I:%M %p')} — {loc}",
            payload={"pickup": pickup.model_dump()},
        )
        return pickup.model_dump()


calendar_service = CalendarService()
