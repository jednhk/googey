from __future__ import annotations

import json
import uuid
from typing import Any

import aiosqlite

from backend.config import settings
from backend.models import (
    ActivityEvent,
    BuyerMessage,
    BuyerThread,
    ChatMessage,
    EscalationRecord,
    ItemRecord,
    PickupRecord,
    PriceComp,
    utc_now_iso,
)


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    condition TEXT NOT NULL DEFAULT 'Used - Good',
    currency TEXT NOT NULL DEFAULT 'SGD',
    list_price REAL,
    target_price REAL,
    floor_price REAL,
    negotiation_notes TEXT NOT NULL DEFAULT '',
    comps_json TEXT NOT NULL DEFAULT '[]',
    image_urls_json TEXT NOT NULL DEFAULT '[]',
    image_paths_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'researching',
    external_listing_id TEXT,
    external_url TEXT,
    marketplace TEXT NOT NULL DEFAULT 'carousell',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    buyer_name TEXT NOT NULL,
    buyer_handle TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    latest_offer REAL,
    agreed_price REAL,
    external_thread_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS buyer_messages (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    text TEXT NOT NULL,
    offer_price REAL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (thread_id) REFERENCES threads(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS escalations (
    id TEXT PRIMARY KEY,
    item_id TEXT,
    thread_id TEXT,
    kind TEXT NOT NULL DEFAULT 'approval',
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    recommended_action TEXT NOT NULL DEFAULT '',
    options_json TEXT NOT NULL DEFAULT '["Approve","Counter","Decline"]',
    status TEXT NOT NULL DEFAULT 'pending',
    resolution TEXT,
    resolution_note TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS pickups (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    buyer_name TEXT NOT NULL,
    agreed_price REAL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    location TEXT NOT NULL,
    calendar_event_id TEXT,
    calendar_html_link TEXT,
    batched_with_pickup_id TEXT,
    status TEXT NOT NULL DEFAULT 'scheduled',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_history (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'web',
    text TEXT NOT NULL,
    image_urls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_log (
    id TEXT PRIMARY KEY,
    run_id TEXT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv_store (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


class Database:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or settings.db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(SCHEMA_SQL)
            await db.commit()

    # --- KV Store ---

    async def set_kv(self, key: str, value: str) -> None:
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO kv_store (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, now),
            )
            await db.commit()

    async def get_kv(self, key: str) -> str | None:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT value FROM kv_store WHERE key = ?", (key,)) as cur:
                row = await cur.fetchone()
                return row[0] if row else None

    # --- Items ---

    def _row_to_item(self, row: aiosqlite.Row) -> ItemRecord:
        comps_raw = json.loads(row["comps_json"] or "[]")
        comps = [PriceComp(**c) for c in comps_raw]
        return ItemRecord(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            category=row["category"],
            condition=row["condition"],
            currency=row["currency"],
            list_price=row["list_price"],
            target_price=row["target_price"],
            floor_price=row["floor_price"],
            negotiation_notes=row["negotiation_notes"],
            comps=comps,
            image_urls=json.loads(row["image_urls_json"] or "[]"),
            image_paths=json.loads(row["image_paths_json"] or "[]"),
            status=row["status"],
            external_listing_id=row["external_listing_id"],
            external_url=row["external_url"],
            marketplace=row["marketplace"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def create_item(
        self,
        *,
        title: str,
        description: str = "",
        category: str = "",
        condition: str = "Used - Good",
        currency: str = "SGD",
        list_price: float | None = None,
        target_price: float | None = None,
        floor_price: float | None = None,
        negotiation_notes: str = "",
        comps: list[dict[str, Any]] | None = None,
        image_urls: list[str] | None = None,
        image_paths: list[str] | None = None,
        status: str = "researching",
        external_listing_id: str | None = None,
        external_url: str | None = None,
        item_id: str | None = None,
    ) -> ItemRecord:
        iid = item_id or new_id("item")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                INSERT INTO items (
                    id, title, description, category, condition, currency,
                    list_price, target_price, floor_price, negotiation_notes,
                    comps_json, image_urls_json, image_paths_json, status,
                    external_listing_id, external_url, marketplace, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'carousell', ?, ?)
                """,
                (
                    iid,
                    title,
                    description,
                    category,
                    condition,
                    currency,
                    list_price,
                    target_price,
                    floor_price,
                    negotiation_notes,
                    json.dumps(comps or []),
                    json.dumps(image_urls or []),
                    json.dumps(image_paths or []),
                    status,
                    external_listing_id,
                    external_url,
                    now,
                    now,
                ),
            )
            await db.commit()
            async with db.execute("SELECT * FROM items WHERE id = ?", (iid,)) as cur:
                row = await cur.fetchone()
                return self._row_to_item(row)

    async def update_item(self, item_id: str, **fields: Any) -> ItemRecord | None:
        allowed = {
            "title",
            "description",
            "category",
            "condition",
            "currency",
            "list_price",
            "target_price",
            "floor_price",
            "negotiation_notes",
            "status",
            "external_listing_id",
            "external_url",
        }
        updates: dict[str, Any] = {}
        for k, v in fields.items():
            if v is None:
                continue
            if k == "comps":
                updates["comps_json"] = json.dumps(v)
            elif k == "image_urls":
                updates["image_urls_json"] = json.dumps(v)
            elif k == "image_paths":
                updates["image_paths_json"] = json.dumps(v)
            elif k in allowed:
                updates[k] = v

        if not updates:
            return await self.get_item(item_id)

        updates["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [item_id]

        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(f"UPDATE items SET {cols} WHERE id = ?", vals)
            await db.commit()
            async with db.execute("SELECT * FROM items WHERE id = ?", (item_id,)) as cur:
                row = await cur.fetchone()
                return self._row_to_item(row) if row else None

    async def get_item(self, item_id: str) -> ItemRecord | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM items WHERE id = ?", (item_id,)) as cur:
                row = await cur.fetchone()
                return self._row_to_item(row) if row else None

    async def list_items(self) -> list[ItemRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM items ORDER BY created_at DESC") as cur:
                rows = await cur.fetchall()
                return [self._row_to_item(r) for r in rows]

    # --- Threads & Buyer Messages ---

    async def get_or_create_thread(
        self,
        *,
        item_id: str,
        buyer_name: str,
        buyer_handle: str | None = None,
        thread_id: str | None = None,
        external_thread_id: str | None = None,
    ) -> BuyerThread:
        handle = buyer_handle or f"@{buyer_name.lower().replace(' ', '_')}"
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if thread_id:
                async with db.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)) as cur:
                    row = await cur.fetchone()
                    if row:
                        return await self._hydrate_thread(db, row)

            async with db.execute(
                "SELECT * FROM threads WHERE item_id = ? AND buyer_handle = ?",
                (item_id, handle),
            ) as cur:
                row = await cur.fetchone()
                if row:
                    return await self._hydrate_thread(db, row)

            tid = thread_id or new_id("thr")
            now = utc_now_iso()
            await db.execute(
                """
                INSERT INTO threads (
                    id, item_id, buyer_name, buyer_handle, status,
                    external_thread_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (tid, item_id, buyer_name, handle, external_thread_id, now, now),
            )
            await db.commit()
            async with db.execute("SELECT * FROM threads WHERE id = ?", (tid,)) as cur:
                row = await cur.fetchone()
                return await self._hydrate_thread(db, row)

    async def _hydrate_thread(self, db: aiosqlite.Connection, row: aiosqlite.Row) -> BuyerThread:
        async with db.execute(
            "SELECT * FROM buyer_messages WHERE thread_id = ? ORDER BY created_at ASC",
            (row["id"],),
        ) as cur:
            mrows = await cur.fetchall()
        messages = [
            BuyerMessage(
                id=m["id"],
                thread_id=m["thread_id"],
                sender=m["sender"],
                text=m["text"],
                offer_price=m["offer_price"],
                created_at=m["created_at"],
            )
            for m in mrows
        ]
        return BuyerThread(
            id=row["id"],
            item_id=row["item_id"],
            buyer_name=row["buyer_name"],
            buyer_handle=row["buyer_handle"],
            status=row["status"],
            latest_offer=row["latest_offer"],
            agreed_price=row["agreed_price"],
            external_thread_id=row["external_thread_id"],
            messages=messages,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def add_buyer_message(
        self,
        *,
        thread_id: str,
        sender: str,
        text: str,
        offer_price: float | None = None,
    ) -> BuyerMessage:
        mid = new_id("msg")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO buyer_messages (id, thread_id, sender, text, offer_price, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mid, thread_id, sender, text, offer_price, now),
            )
            if offer_price is not None:
                await db.execute(
                    "UPDATE threads SET latest_offer = ?, updated_at = ? WHERE id = ?",
                    (offer_price, now, thread_id),
                )
            else:
                await db.execute(
                    "UPDATE threads SET updated_at = ? WHERE id = ?",
                    (now, thread_id),
                )
            await db.commit()
        return BuyerMessage(
            id=mid,
            thread_id=thread_id,
            sender=sender,
            text=text,
            offer_price=offer_price,
            created_at=now,
        )

    async def update_thread(
        self,
        thread_id: str,
        *,
        status: str | None = None,
        latest_offer: float | None = None,
        agreed_price: float | None = None,
    ) -> BuyerThread | None:
        updates: dict[str, Any] = {}
        if status is not None:
            updates["status"] = status
        if latest_offer is not None:
            updates["latest_offer"] = latest_offer
        if agreed_price is not None:
            updates["agreed_price"] = agreed_price
        if not updates:
            return await self.get_thread(thread_id)
        updates["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [thread_id]
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(f"UPDATE threads SET {cols} WHERE id = ?", vals)
            await db.commit()
            async with db.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)) as cur:
                row = await cur.fetchone()
                return await self._hydrate_thread(db, row) if row else None

    async def get_thread(self, thread_id: str) -> BuyerThread | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)) as cur:
                row = await cur.fetchone()
                return await self._hydrate_thread(db, row) if row else None

    async def list_threads(self, item_id: str | None = None) -> list[BuyerThread]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            if item_id:
                q = "SELECT * FROM threads WHERE item_id = ? ORDER BY updated_at DESC"
                params: tuple[Any, ...] = (item_id,)
            else:
                q = "SELECT * FROM threads ORDER BY updated_at DESC"
                params = ()
            async with db.execute(q, params) as cur:
                rows = await cur.fetchall()
            return [await self._hydrate_thread(db, r) for r in rows]

    # --- Escalations ---

    def _row_to_escalation(self, row: aiosqlite.Row) -> EscalationRecord:
        return EscalationRecord(
            id=row["id"],
            item_id=row["item_id"],
            thread_id=row["thread_id"],
            kind=row["kind"],
            title=row["title"],
            summary=row["summary"],
            recommended_action=row["recommended_action"],
            options=json.loads(row["options_json"] or '["Approve","Counter","Decline"]'),
            status=row["status"],
            resolution=row["resolution"],
            resolution_note=row["resolution_note"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

    async def create_escalation(
        self,
        *,
        title: str,
        summary: str,
        kind: str = "approval",
        item_id: str | None = None,
        thread_id: str | None = None,
        recommended_action: str = "",
        options: list[str] | None = None,
    ) -> EscalationRecord:
        eid = new_id("esc")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                INSERT INTO escalations (
                    id, item_id, thread_id, kind, title, summary,
                    recommended_action, options_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    eid,
                    item_id,
                    thread_id,
                    kind,
                    title,
                    summary,
                    recommended_action,
                    json.dumps(options or ["Approve", "Counter", "Decline"]),
                    now,
                ),
            )
            await db.commit()
            async with db.execute("SELECT * FROM escalations WHERE id = ?", (eid,)) as cur:
                row = await cur.fetchone()
                return self._row_to_escalation(row)

    async def resolve_escalation(
        self, escalation_id: str, *, decision: str, note: str | None = None
    ) -> EscalationRecord | None:
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                UPDATE escalations
                SET status = 'resolved', resolution = ?, resolution_note = ?, resolved_at = ?
                WHERE id = ?
                """,
                (decision, note, now, escalation_id),
            )
            await db.commit()
            async with db.execute(
                "SELECT * FROM escalations WHERE id = ?", (escalation_id,)
            ) as cur:
                row = await cur.fetchone()
                return self._row_to_escalation(row) if row else None

    async def get_escalation(self, escalation_id: str) -> EscalationRecord | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM escalations WHERE id = ?", (escalation_id,)
            ) as cur:
                row = await cur.fetchone()
                return self._row_to_escalation(row) if row else None

    async def list_escalations(self, only_pending: bool = False) -> list[EscalationRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            q = (
                "SELECT * FROM escalations WHERE status = 'pending' ORDER BY created_at DESC"
                if only_pending
                else "SELECT * FROM escalations ORDER BY created_at DESC"
            )
            async with db.execute(q) as cur:
                rows = await cur.fetchall()
                return [self._row_to_escalation(r) for r in rows]

    # --- Pickups ---

    def _row_to_pickup(self, row: aiosqlite.Row) -> PickupRecord:
        return PickupRecord(
            id=row["id"],
            item_id=row["item_id"],
            thread_id=row["thread_id"],
            buyer_name=row["buyer_name"],
            agreed_price=row["agreed_price"],
            start_time=row["start_time"],
            end_time=row["end_time"],
            location=row["location"],
            calendar_event_id=row["calendar_event_id"],
            calendar_html_link=row["calendar_html_link"],
            batched_with_pickup_id=row["batched_with_pickup_id"],
            status=row["status"],
            created_at=row["created_at"],
        )

    async def create_pickup(
        self,
        *,
        item_id: str,
        thread_id: str,
        buyer_name: str,
        agreed_price: float | None,
        start_time: str,
        end_time: str,
        location: str,
        calendar_event_id: str | None = None,
        calendar_html_link: str | None = None,
        batched_with_pickup_id: str | None = None,
    ) -> PickupRecord:
        pid = new_id("pkp")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                INSERT INTO pickups (
                    id, item_id, thread_id, buyer_name, agreed_price,
                    start_time, end_time, location, calendar_event_id,
                    calendar_html_link, batched_with_pickup_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?)
                """,
                (
                    pid,
                    item_id,
                    thread_id,
                    buyer_name,
                    agreed_price,
                    start_time,
                    end_time,
                    location,
                    calendar_event_id,
                    calendar_html_link,
                    batched_with_pickup_id,
                    now,
                ),
            )
            await db.commit()
            async with db.execute("SELECT * FROM pickups WHERE id = ?", (pid,)) as cur:
                row = await cur.fetchone()
                return self._row_to_pickup(row)

    async def list_pickups(self) -> list[PickupRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM pickups ORDER BY start_time ASC") as cur:
                rows = await cur.fetchall()
                return [self._row_to_pickup(r) for r in rows]

    # --- Chat History & Activity Log ---

    async def add_chat_message(
        self,
        *,
        role: str,
        text: str,
        channel: str = "web",
        image_urls: list[str] | None = None,
    ) -> ChatMessage:
        cid = new_id("chat")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO chat_history (id, role, channel, text, image_urls_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, role, channel, text, json.dumps(image_urls or []), now),
            )
            await db.commit()
        return ChatMessage(
            id=cid,
            role=role,
            channel=channel,
            text=text,
            image_urls=image_urls or [],
            created_at=now,
        )

    async def list_chat_history(self, limit: int = 50) -> list[ChatMessage]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM chat_history ORDER BY created_at DESC LIMIT ?", (limit,)
            ) as cur:
                rows = await cur.fetchall()
        rows = list(reversed(rows))
        return [
            ChatMessage(
                id=r["id"],
                role=r["role"],
                channel=r["channel"],
                text=r["text"],
                image_urls=json.loads(r["image_urls_json"] or "[]"),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    async def add_activity(
        self,
        *,
        type: str,
        title: str,
        detail: str = "",
        payload: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> ActivityEvent:
        aid = new_id("act")
        now = utc_now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO activity_log (id, run_id, type, title, detail, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, run_id, type, title, detail, json.dumps(payload or {}), now),
            )
            await db.commit()
        return ActivityEvent(
            id=aid,
            run_id=run_id,
            type=type,
            title=title,
            detail=detail,
            payload=payload or {},
            created_at=now,
        )

    async def list_activity(self, limit: int = 60) -> list[ActivityEvent]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM activity_log ORDER BY created_at DESC LIMIT ?", (limit,)
            ) as cur:
                rows = await cur.fetchall()
        return [
            ActivityEvent(
                id=r["id"],
                run_id=r["run_id"],
                type=r["type"],
                title=r["title"],
                detail=r["detail"],
                payload=json.loads(r["payload_json"] or "{}"),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    async def reset_demo_data(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(
                """
                DELETE FROM buyer_messages;
                DELETE FROM pickups;
                DELETE FROM escalations;
                DELETE FROM threads;
                DELETE FROM items;
                DELETE FROM chat_history;
                DELETE FROM activity_log;
                """
            )
            await db.commit()


db = Database()
