from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class PriceComp(BaseModel):
    source: str
    title: str
    price: float
    currency: str = "SGD"
    url: str | None = None
    condition: str | None = None


class ItemRecord(BaseModel):
    id: str
    title: str
    description: str = ""
    category: str = ""
    condition: str = "Used - Good"
    currency: str = "SGD"
    list_price: float | None = None
    target_price: float | None = None
    floor_price: float | None = None
    negotiation_notes: str = ""
    comps: list[PriceComp] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    image_paths: list[str] = Field(default_factory=list)
    status: Literal[
        "researching",
        "listed",
        "negotiating",
        "reserved",
        "sold",
        "cancelled",
    ] = "researching"
    external_listing_id: str | None = None
    external_url: str | None = None
    marketplace: str = "carousell"
    created_at: str
    updated_at: str


class BuyerMessage(BaseModel):
    id: str
    thread_id: str
    sender: Literal["buyer", "agent", "owner", "system"]
    text: str
    offer_price: float | None = None
    created_at: str


class BuyerThread(BaseModel):
    id: str
    item_id: str
    buyer_name: str
    buyer_handle: str
    status: Literal[
        "active",
        "offer_pending",
        "escalated",
        "scheduled",
        "accepted",
        "declined",
        "closed",
    ] = "active"
    latest_offer: float | None = None
    agreed_price: float | None = None
    external_thread_id: str | None = None
    messages: list[BuyerMessage] = Field(default_factory=list)
    created_at: str
    updated_at: str


class EscalationRecord(BaseModel):
    id: str
    item_id: str | None = None
    thread_id: str | None = None
    kind: Literal[
        "below_floor_offer",
        "ambiguous_request",
        "captcha_or_login",
        "schedule_conflict",
        "approval",
        "info",
    ] = "approval"
    title: str
    summary: str
    recommended_action: str = ""
    options: list[str] = Field(default_factory=lambda: ["Approve", "Counter", "Decline"])
    status: Literal["pending", "resolved"] = "pending"
    resolution: str | None = None
    resolution_note: str | None = None
    created_at: str
    resolved_at: str | None = None


class PickupRecord(BaseModel):
    id: str
    item_id: str
    thread_id: str
    buyer_name: str
    agreed_price: float | None = None
    start_time: str
    end_time: str
    location: str
    calendar_event_id: str | None = None
    calendar_html_link: str | None = None
    batched_with_pickup_id: str | None = None
    status: Literal["scheduled", "completed", "cancelled"] = "scheduled"
    created_at: str


class ActivityEvent(BaseModel):
    id: str
    run_id: str | None = None
    type: str
    title: str
    detail: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant", "system"]
    channel: Literal["web", "telegram", "voice"] = "web"
    text: str
    image_urls: list[str] = Field(default_factory=list)
    created_at: str


class DashboardState(BaseModel):
    marketplace_mode: str
    calendar_connected: bool
    telegram_connected: bool
    mcp_public_url: str
    items: list[ItemRecord]
    threads: list[BuyerThread]
    escalations: list[EscalationRecord]
    pickups: list[PickupRecord]
    chat_history: list[ChatMessage]
    activity: list[ActivityEvent]
    active_runs: list[dict[str, Any]] = Field(default_factory=list)


# --- API Request Models ---


class OwnerChatRequest(BaseModel):
    text: str
    channel: Literal["web", "telegram", "voice"] = "web"


class BuyerMessageRequest(BaseModel):
    buyer_name: str
    buyer_handle: str | None = None
    text: str
    offer_price: float | None = None
    thread_id: str | None = None


class ResolveEscalationRequest(BaseModel):
    decision: str
    note: str | None = None


class UpdateSettingsRequest(BaseModel):
    marketplace_mode: Literal["simulator", "carousell_chrome"] | None = None
    mcp_public_url: str | None = None
    default_pickup_location: str | None = None


def utc_now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"
