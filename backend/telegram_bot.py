from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from backend.config import UPLOADS_DIR, settings
from backend.db import db, new_id
from backend.events import event_bus
from backend.workflows import (
    trigger_owner_chat,
    trigger_resolve_escalation,
    trigger_sell_item,
)

logger = logging.getLogger(__name__)


class TelegramBridge:
    """
    Two-way Telegram bot:
    - Owner can drop a photo (+ caption) to trigger the full sell pipeline from their phone.
    - Owner receives proactive pings & inline Approve / Counter / Decline buttons for escalations.
    - Automatically remembers the owner's `chat_id` on first message (or uses TELEGRAM_CHAT_ID from .env).
    """

    def __init__(self) -> None:
        self._app: Application | None = None
        self._running: bool = False

    def is_connected(self) -> bool:
        return self._running and bool(settings.telegram_api_key)

    async def _get_chat_id(self) -> int | None:
        if settings.telegram_chat_id:
            try:
                return int(settings.telegram_chat_id)
            except ValueError:
                pass
        saved = await db.get_kv("telegram_chat_id")
        if saved:
            try:
                return int(saved)
            except ValueError:
                pass
        return None

    async def _remember_chat(self, chat_id: int) -> None:
        await db.set_kv("telegram_chat_id", str(chat_id))

    async def start(self) -> None:
        if not settings.telegram_api_key:
            logger.info("TELEGRAM_API_KEY not set; Telegram bridge disabled.")
            return
        try:
            self._app = Application.builder().token(settings.telegram_api_key).build()
            self._app.add_handler(CommandHandler("start", self._on_start))
            self._app.add_handler(CommandHandler("status", self._on_status))
            self._app.add_handler(MessageHandler(filters.PHOTO, self._on_photo))
            self._app.add_handler(
                MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_text)
            )
            self._app.add_handler(CallbackQueryHandler(self._on_callback))

            await self._app.initialize()
            await self._app.start()
            if self._app.updater:
                await self._app.updater.start_polling(drop_pending_updates=True)
            self._running = True
            event_bus.register_hook(self._on_backend_event)
            logger.info("Telegram bridge started (polling).")
        except Exception:
            logger.exception("Failed to start Telegram bridge")
            self._running = False

    async def stop(self) -> None:
        if not self._app:
            return
        try:
            if self._app.updater and self._running:
                await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()
        except Exception:
            logger.exception("Error stopping Telegram bridge")
        finally:
            self._running = False

    # --- Outbound pings from EventBus ---

    async def _on_backend_event(self, event: dict[str, Any]) -> None:
        if not self._app or not self._running:
            return
        chat_id = await self._get_chat_id()
        if not chat_id:
            return

        etype = event.get("type")
        payload = event.get("payload") or {}

        try:
            if etype == "escalation.created":
                esc = payload.get("escalation") or {}
                eid = esc.get("id", "")
                options = esc.get("options") or ["Approve", "Counter", "Decline"]
                rec = esc.get("recommended_action")
                text = f"🔔 *Action Needed: {esc.get('title', 'Approval')}*\n\n{esc.get('summary', '')}"
                if rec:
                    text += f"\n\n💡 _Suggested:_ {rec}"
                buttons = [
                    [
                        InlineKeyboardButton(opt, callback_data=f"esc:{eid}:{opt}")
                        for opt in options[:3]
                    ]
                ]
                await self._app.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup(buttons),
                )

            elif etype == "owner.notification":
                title = event.get("title", "Update")
                msg = payload.get("message") or event.get("detail", "")
                await self._app.bot.send_message(
                    chat_id=chat_id,
                    text=f"✨ *{title}*\n{msg}",
                    parse_mode="Markdown",
                )

            elif etype == "pickup.booked":
                pkp = payload.get("pickup") or {}
                batch_tag = " (batched back-to-back!)" if pkp.get("batched_with_pickup_id") else ""
                link = pkp.get("calendar_html_link")
                text = (
                    f"📅 *Pickup Booked{batch_tag}*\n"
                    f"Buyer: {pkp.get('buyer_name')}\n"
                    f"When: {pkp.get('start_time')}\n"
                    f"Where: {pkp.get('location')}"
                )
                if link:
                    text += f"\n[Open in Google Calendar]({link})"
                await self._app.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode="Markdown",
                )

            elif etype == "chat.message":
                msg = payload.get("message") or {}
                if msg.get("role") == "assistant" and msg.get("channel") == "telegram":
                    await self._app.bot.send_message(
                        chat_id=chat_id,
                        text=msg.get("text", ""),
                    )
        except Exception:
            logger.exception("Failed to send Telegram event %s", etype)

    # --- Inbound handlers from Owner ---

    async def _on_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_chat or not update.message:
            return
        await self._remember_chat(update.effective_chat.id)
        await update.message.reply_text(
            "Connected! I'm your Googey personal proxy.\n"
            "• Send a photo (with optional caption) to research & list on Carousell.\n"
            "• Send /status for active deals & pickups.\n"
            "• I'll ping you here whenever a buyer needs your approval."
        )

    async def _on_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_chat or not update.message:
            return
        await self._remember_chat(update.effective_chat.id)
        items = await db.list_items()
        pending = await db.list_escalations(only_pending=True)
        pickups = await db.list_pickups()
        lines = [
            f"📦 Items tracked: {len(items)}",
            f"🔔 Pending approvals: {len(pending)}",
            f"📅 Scheduled pickups: {len(pickups)}",
        ]
        for it in items[:5]:
            price = f"{it.currency} {it.list_price:.0f}" if it.list_price else "researching..."
            lines.append(f"• {it.title} — {price} [{it.status}]")
        await update.message.reply_text("\n".join(lines))

    async def _on_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_chat or not update.message or not update.message.photo:
            return
        await self._remember_chat(update.effective_chat.id)
        largest = update.message.photo[-1]
        tg_file = await context.bot.get_file(largest.file_id)
        fname = f"{new_id('tg')}.jpg"
        dest = Path(UPLOADS_DIR) / fname
        await tg_file.download_to_drive(custom_path=str(dest))

        caption = update.message.caption or "Help me sell this"
        await update.message.reply_text(
            "Got the photo! Researching market prices and listing it now — I'll update you shortly."
        )
        await trigger_sell_item(
            image_paths=[str(dest)],
            image_urls=[f"/uploads/{fname}"],
            note=caption,
            channel="telegram",
        )

    async def _on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.effective_chat or not update.message or not update.message.text:
            return
        await self._remember_chat(update.effective_chat.id)
        await trigger_owner_chat(text=update.message.text, channel="telegram")

    async def _on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.data:
            return
        await query.answer()
        if query.data.startswith("esc:"):
            _, esc_id, decision = query.data.split(":", 2)
            try:
                await trigger_resolve_escalation(escalation_id=esc_id, decision=decision)
                await query.edit_message_text(
                    f"✅ Recorded decision: *{decision}* — executing now!",
                    parse_mode="Markdown",
                )
            except Exception as exc:
                await query.edit_message_text(f"⚠️ Could not resolve escalation: {exc}")


telegram_bridge = TelegramBridge()
