from __future__ import annotations

import logging
from typing import Any

from backend.config import settings
from backend.db import db
from backend.events import event_bus
from backend.marketplace.base import HumanActionRequiredError, MarketplaceAdapter
from backend.marketplace.simulator import SimulatorMarketplaceAdapter

logger = logging.getLogger(__name__)

# Indicators that Carousell requires human login or anti-bot verification.
# We NEVER attempt to solve or bypass challenges — we immediately pause and
# alert the owner to complete verification in their visible Chrome window.
_CHALLENGE_KEYWORDS = (
    "verify you are human",
    "attention required",
    "cf-turnstile",
    "recaptcha",
    "hcaptcha",
    "challenge-platform",
    "just a moment",
)


class CarousellChromeAdapter(MarketplaceAdapter):
    """
    Routes Carousell actions through a VISIBLE Chrome browser on your Mac via CDP
    (launched with `./scripts/launch_chrome_debug.sh` so you stay logged in).

    If Carousell shows a login prompt or CAPTCHA/human-verification gate, this adapter
    immediately stops, creates a `captcha_or_login` escalation (pinging Telegram + Web UI),
    and waits for you to complete it directly in your visible Chrome window.
    """

    name = "carousell_chrome"

    def __init__(self) -> None:
        self._mirror = SimulatorMarketplaceAdapter()

    async def _connect_page(self, target_url: str):
        from playwright.async_api import async_playwright

        pw = await async_playwright().start()
        try:
            browser = await pw.chromium.connect_over_cdp(settings.chrome_cdp_url)
        except Exception as exc:
            await pw.stop()
            raise HumanActionRequiredError(
                f"Could not connect to visible Chrome at {settings.chrome_cdp_url}. "
                "Run `./scripts/launch_chrome_debug.sh` and log into Carousell first.",
                url=target_url,
            ) from exc

        contexts = browser.contexts
        context = contexts[0] if contexts else await browser.new_context()
        page = None
        for p in context.pages:
            if "carousell" in (p.url or "").lower():
                page = p
                break
        if page is None:
            page = await context.new_page()

        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
        await self._check_human_gate(page)
        return pw, browser, page

    async def _check_human_gate(self, page) -> None:
        url = (page.url or "").lower()
        title = (await page.title()).lower()
        body_snippet = ""
        try:
            body_snippet = (await page.inner_text("body"))[:1500].lower()
        except Exception:
            pass

        if any(k in title or k in body_snippet for k in _CHALLENGE_KEYWORDS):
            raise HumanActionRequiredError(
                "Carousell is showing a human verification / CAPTCHA check in your Chrome window. "
                "Please complete it manually in Chrome, then click Resume.",
                url=page.url,
            )
        if "/login" in url or "log in to carousell" in body_snippet:
            raise HumanActionRequiredError(
                "Carousell requires you to log in. Please log into your account in the visible Chrome window, "
                "then click Resume.",
                url=page.url,
            )

    async def _escalate_human_action(self, item_id: str | None, err: HumanActionRequiredError) -> None:
        esc = await db.create_escalation(
            item_id=item_id,
            kind="captcha_or_login",
            title="Carousell needs you in Chrome",
            summary=str(err),
            recommended_action="Complete login/verification in your visible Chrome window, then tap Resume.",
            options=["Resume", "Switch to Simulator"],
        )
        await event_bus.publish(
            "escalation.created",
            title=esc.title,
            detail=esc.summary,
            payload={"escalation": esc.model_dump()},
        )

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
        sell_url = f"{settings.carousell_base_url.rstrip('/')}/sell/"
        pw = None
        try:
            pw, _browser, page = await self._connect_page(sell_url)

            # Upload photos if file input is present on the sell page
            if image_paths:
                file_input = page.locator('input[type="file"]').first
                if await file_input.count() > 0:
                    await file_input.set_input_files(image_paths)
                    await page.wait_for_timeout(1500)

            # Fill title, price, description where matching inputs exist
            for selector, value in [
                ('input[name="title"], input[placeholder*="Listing title" i]', title),
                ('input[name="price"], input[placeholder*="Price" i]', str(int(round(price)))),
                ('textarea[name="description"], textarea[placeholder*="Describe" i]', description),
            ]:
                loc = page.locator(selector).first
                if await loc.count() > 0:
                    await loc.fill(value)

            await self._check_human_gate(page)

            # Mirror into local DB so UI stays synced; user can review/publish in Chrome
            # or click List Now if the button is enabled.
            submit = page.locator('button:has-text("List now"), button:has-text("Post")').first
            published_url = page.url
            if await submit.count() > 0 and await submit.is_enabled():
                await submit.click()
                await page.wait_for_timeout(2500)
                await self._check_human_gate(page)
                published_url = page.url

            item = await db.update_item(
                item_id,
                title=title,
                description=description,
                list_price=price,
                condition=condition,
                category=category,
                status="listed",
                external_listing_id=f"chrome_{item_id}",
                external_url=published_url,
            )
            if item:
                await event_bus.publish(
                    "item.updated",
                    title=f"Carousell Chrome: {item.title}",
                    detail=f"Prepared/listed at {item.currency} {price:.0f} ({published_url})",
                    payload={"item": item.model_dump()},
                )
            return {
                "external_listing_id": f"chrome_{item_id}",
                "external_url": published_url,
                "status": "listed",
            }
        except HumanActionRequiredError as err:
            await self._escalate_human_action(item_id, err)
            raise
        finally:
            if pw is not None:
                await pw.stop()

    async def list_threads(self, item_id: str | None = None) -> list[dict[str, Any]]:
        # Returns tracked threads mirrored in SQLite (can be augmented by inbox sync)
        return await self._mirror.list_threads(item_id=item_id)

    async def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        return await self._mirror.get_thread(thread_id)

    async def reply_to_buyer(self, *, thread_id: str, text: str) -> dict[str, Any]:
        thread = await db.get_thread(thread_id)
        if thread and thread.external_thread_id:
            inbox_url = f"{settings.carousell_base_url.rstrip('/')}/inbox/{thread.external_thread_id}"
            pw = None
            try:
                pw, _browser, page = await self._connect_page(inbox_url)
                box = page.locator('textarea, input[placeholder*="Type" i]').first
                if await box.count() > 0:
                    await box.fill(text)
                    await box.press("Enter")
                    await page.wait_for_timeout(800)
                    await self._check_human_gate(page)
            except HumanActionRequiredError as err:
                await self._escalate_human_action(thread.item_id, err)
                raise
            finally:
                if pw is not None:
                    await pw.stop()
        return await self._mirror.reply_to_buyer(thread_id=thread_id, text=text)

    async def accept_offer(
        self, *, thread_id: str, agreed_price: float
    ) -> dict[str, Any]:
        return await self._mirror.accept_offer(thread_id=thread_id, agreed_price=agreed_price)
