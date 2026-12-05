from __future__ import annotations

from typing import Any

from backend.db import db, new_id
from backend.events import event_bus
from backend.marketplace.base import MarketplaceAdapter


class SimulatorMarketplaceAdapter(MarketplaceAdapter):
    """Stage-proof Carousell-style marketplace backed by SQLite + real-time EventBus."""

    name = "simulator"

    async def create_listing(
        self,
        *,
        item_id: str,
        title: str,
        description: str,
        price: float,
        condition: str,
        category: str,
        image_paths: list[str],
    ) -> dict[str, Any]:
        ext_id = new_id("carousell")
        ext_url = f"/marketplace/listings/{item_id}"
        item = await db.update_item(
            item_id,
            title=title,
            description=description,
            list_price=price,
            condition=condition,
            category=category,
            status="listed",
            external_listing_id=ext_id,
            external_url=ext_url,
        )
        if item:
            await event_bus.publish(
                "item.updated",
                title=f"Listed on Carousell: {item.title}",
                detail=f"Listed at {item.currency} {price:.0f} (floor {item.floor_price or 'auto'})",
                payload={"item": item.model_dump()},
            )
        return {
            "external_listing_id": ext_id,
            "external_url": ext_url,
            "status": "listed",
        }

    async def list_threads(self, item_id: str | None = None) -> list[dict[str, Any]]:
        threads = await db.list_threads(item_id=item_id)
        return [t.model_dump() for t in threads]

    async def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        thread = await db.get_thread(thread_id)
        return thread.model_dump() if thread else None

    async def reply_to_buyer(self, *, thread_id: str, text: str) -> dict[str, Any]:
        thread = await db.get_thread(thread_id)
        if not thread:
            raise ValueError(f"Thread {thread_id} not found")

        msg = await db.add_buyer_message(thread_id=thread_id, sender="agent", text=text)
        updated_thread = await db.update_thread(thread_id, status="active")
        item = await db.get_item(thread.item_id)
        if item and item.status == "listed":
            item = await db.update_item(item.id, status="negotiating")
            if item:
                await event_bus.publish(
                    "item.updated",
                    title=f"Negotiating: {item.title}",
                    detail=f"Active chat with {thread.buyer_name}",
                    payload={"item": item.model_dump()},
                    persist=False,
                )

        await event_bus.publish(
            "message.new",
            title=f"Replied to {thread.buyer_name}",
            detail=text,
            payload={
                "thread_id": thread_id,
                "item_id": thread.item_id,
                "message": msg.model_dump(),
            },
        )
        if updated_thread:
            await event_bus.publish(
                "thread.updated",
                title=f"Thread updated: {updated_thread.buyer_name}",
                payload={"thread": updated_thread.model_dump()},
                persist=False,
            )
        return {"message": msg.model_dump(), "thread_id": thread_id}

    async def accept_offer(
        self, *, thread_id: str, agreed_price: float
    ) -> dict[str, Any]:
        thread = await db.get_thread(thread_id)
        if not thread:
            raise ValueError(f"Thread {thread_id} not found")

        updated_thread = await db.update_thread(
            thread_id, status="accepted", agreed_price=agreed_price
        )
        item = await db.update_item(thread.item_id, status="reserved")
        if item:
            await event_bus.publish(
                "item.updated",
                title=f"Offer accepted: {item.title}",
                detail=f"Reserved for {thread.buyer_name} at {item.currency} {agreed_price:.0f}",
                payload={"item": item.model_dump()},
            )
        if updated_thread:
            await event_bus.publish(
                "thread.updated",
                title=f"Accepted {thread.buyer_name}'s offer (${agreed_price:.0f})",
                payload={"thread": updated_thread.model_dump()},
                persist=False,
            )
        return {
            "thread_id": thread_id,
            "item_id": thread.item_id,
            "agreed_price": agreed_price,
            "status": "accepted",
        }
