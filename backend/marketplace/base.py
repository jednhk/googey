from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class HumanActionRequiredError(RuntimeError):
    """Raised when a marketplace requires manual human login or CAPTCHA verification in the visible browser."""

    def __init__(self, message: str, url: str | None = None) -> None:
        super().__init__(message)
        self.url = url


class MarketplaceAdapter(ABC):
    """Pluggable interface shared by the Carousell simulator and the local visible-Chrome Carousell bridge."""

    name: str

    @abstractmethod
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
        """Publish a listing and return {external_listing_id, external_url, status}."""

    @abstractmethod
    async def list_threads(self, item_id: str | None = None) -> list[dict[str, Any]]:
        """Return buyer conversation threads."""

    @abstractmethod
    async def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        """Return a single conversation thread with full message history."""

    @abstractmethod
    async def reply_to_buyer(self, *, thread_id: str, text: str) -> dict[str, Any]:
        """Send a reply message to a buyer thread."""

    @abstractmethod
    async def accept_offer(
        self, *, thread_id: str, agreed_price: float
    ) -> dict[str, Any]:
        """Mark an offer accepted / item reserved for this buyer."""
