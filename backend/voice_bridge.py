from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from backend.agent_runner import agent_runner
from backend.calendar_service import calendar_service
from backend.config import UPLOADS_DIR, settings
from backend.db import db, new_id
from backend.events import event_bus
from backend.workflows import (
    trigger_resolve_escalation,
    trigger_sell_item,
)

logger = logging.getLogger(__name__)

LIVE_SYSTEM_INSTRUCTION = """
You are Jed's personal voice and camera proxy ("Googey") — warm, sharp, concise, and proactive.
You are the real-time front desk to Jed's parallel autonomous Managed Agents ("seller pods") that
research Singapore market prices, publish Carousell listings, negotiate with buyers, and batch
pickups onto Jed's Google Calendar.

How to work with Jed on a live video sweep:
1. When Jed shows you an item to sell:
   - Immediately acknowledge what you see and call `snap_photo` to capture a crisp high-res photo from his phone.
   - If Jed hasn't already mentioned condition, accessories/box, or a minimum price, ask ONE short, natural follow-up question (e.g., "Got your Sony XM5s, snapped! Any wear, and got a floor price in mind?").
   - If Jed shows another angle or label, call `snap_photo` again so the listing gets multiple crisp shots.
   - As soon as you have the basic details (or Jed says "just list it" / already gave the details), call `start_listing_agent` right away to spawn a dedicated background seller agent for that item, then tell Jed "Seller agent's on it — what's next?" so he can move straight to the next item.
   - If Jed changes his mind on an item before listing, call `clear_snapped_photos`.

How to handle status rundowns and approvals:
2. When Jed asks for a rundown ("what's outstanding?", "give me a rundown", "any offers?"):
   - Call `get_dashboard_summary` immediately.
   - Deliver a crisp, executive spoken update in 2–4 short sentences: how many items are live/researching, any pending offers waiting on his yes/no (mention buyer name & offer vs floor), and any upcoming pickups.
3. When Jed approves, counters, or declines a pending offer by voice (e.g., "approve Sarah", "counter her at 245", "decline that"):
   - Call `resolve_escalation` immediately using the buyer_name or escalation_id. NEVER ask Jed to read out an escalation ID.
4. For any other multi-step action (e.g., messaging a specific buyer or checking calendar details), call `delegate_to_managed_agent`.

Style rules:
- Keep every spoken response crisp (1–3 sentences) and natural.
- Because all tools run asynchronously in the background, briefly acknowledge what you're doing and stay conversational — never go dead silent.
""".strip()


def _build_live_tools() -> list[types.Tool]:
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="snap_photo",
                    description=(
                        "Trigger a crisp, high-resolution photo capture from Jed's phone camera for the "
                        "current item being shown. Call this as soon as Jed holds up an item clearly, "
                        "and call it again if he shows a second angle or model label."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={
                        "type": "object",
                        "properties": {
                            "angle": {
                                "type": "string",
                                "description": "Short label for the shot, e.g. 'front', 'back', 'label', 'accessories'.",
                            },
                            "item_hint": {
                                "type": "string",
                                "description": "What item you see in frame, e.g. 'Sony WH-1000XM5 headphones'.",
                            },
                        },
                    },
                ),
                types.FunctionDeclaration(
                    name="start_listing_agent",
                    description=(
                        "Dispatch a dedicated background Managed Agent seller pod using all snapped photos "
                        "for the current item (or automatically snapping one if none snapped yet). "
                        "It will research real Singapore comps, set list/target/floor pricing, and list on Carousell."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={
                        "type": "object",
                        "properties": {
                            "item_name": {
                                "type": "string",
                                "description": "Best identification of the item from live video & conversation.",
                            },
                            "note": {
                                "type": "string",
                                "description": (
                                    "All condition details, included accessories/box, and any floor/target price "
                                    "constraints Jed mentioned."
                                ),
                            },
                        },
                        "required": ["note"],
                    },
                ),
                types.FunctionDeclaration(
                    name="clear_snapped_photos",
                    description="Discard currently staged/snapped photos if Jed decides not to list the item or wants to retake.",
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={"type": "object", "properties": {}},
                ),
                types.FunctionDeclaration(
                    name="get_dashboard_summary",
                    description=(
                        "Instantly read all active sales, buyer negotiations, pending approvals/escalations, "
                        "and scheduled Google Calendar pickups."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={"type": "object", "properties": {}},
                ),
                types.FunctionDeclaration(
                    name="resolve_escalation",
                    description=(
                        "Resolve a pending buyer offer or escalation by voice (Approve, Counter, or Decline). "
                        "You may pass `escalation_id` OR `buyer_name` (or leave both empty if there is only one pending)."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={
                        "type": "object",
                        "properties": {
                            "escalation_id": {
                                "type": "string",
                                "description": "Optional ID of the pending escalation (from get_dashboard_summary).",
                            },
                            "buyer_name": {
                                "type": "string",
                                "description": "Optional buyer name (e.g. 'Sarah') to match the pending escalation.",
                            },
                            "decision": {
                                "type": "string",
                                "description": "Owner decision: Approve, Counter, or Decline.",
                            },
                            "note": {
                                "type": "string",
                                "description": "Optional instruction, e.g. counter price '$245' or pickup preference.",
                            },
                        },
                        "required": ["decision"],
                    },
                ),
                types.FunctionDeclaration(
                    name="delegate_to_managed_agent",
                    description="Delegate any other complex marketplace, research, or calendar task to a background Managed Agent.",
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters_json_schema={
                        "type": "object",
                        "properties": {
                            "instruction": {
                                "type": "string",
                                "description": "Clear instruction for the Managed Agent.",
                            }
                        },
                        "required": ["instruction"],
                    },
                ),
            ]
        )
    ]


class VoiceBridgeManager:
    """Tracks active WebSocket voice sessions so backend milestones & escalations can be spoken proactively."""

    def __init__(self) -> None:
        self._active_sessions: set[Any] = set()
        event_bus.register_hook(self._on_backend_event)

    async def _on_backend_event(self, event: dict[str, Any]) -> None:
        if not self._active_sessions:
            return
        etype = event.get("type")
        payload = event.get("payload") or {}
        prompt: str | None = None

        if etype == "escalation.created":
            esc = payload.get("escalation") or {}
            prompt = (
                f"[LIVE ALERT from background seller agent] Escalation {esc.get('id')}: "
                f"{esc.get('title')} — {esc.get('summary')}. "
                f"Recommended: {esc.get('recommended_action')}. "
                "Briefly tell Jed out loud in 1-2 sentences and ask if he wants to approve, counter, or decline."
            )
        elif etype == "pickup.booked":
            pkp = payload.get("pickup") or {}
            batch = " (batched back-to-back)" if pkp.get("batched_with_pickup_id") else ""
            prompt = (
                f"[LIVE UPDATE] Pickup booked{batch} with {pkp.get('buyer_name')} "
                f"at {pkp.get('start_time')}. Give Jed a crisp 1-sentence heads up."
            )
        elif etype == "item.updated":
            item = payload.get("item") or {}
            if item.get("status") == "listed" and item.get("list_price"):
                prompt = (
                    f"[LIVE UPDATE] Background seller agent just listed '{item.get('title')}' "
                    f"at {item.get('currency', 'SGD')} {item.get('list_price'):.0f} "
                    f"(floor {item.get('floor_price') or 'auto'}). "
                    "Give Jed a quick, natural 1-sentence heads up without derailing what he's currently showing."
                )

        if not prompt:
            return

        for session in list(self._active_sessions):
            try:
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
                    turn_complete=True,
                )
            except Exception:
                logger.debug("Could not push live alert to a voice session")

    async def handle_websocket(self, ws: WebSocket) -> None:
        await ws.accept()
        if not settings.gemini_api_key:
            await ws.send_json({"type": "error", "message": "GEMINI_API_KEY is not configured."})
            await ws.close()
            return

        latest_frame: dict[str, bytes | None] = {"jpeg": None}
        staged_photos: list[dict[str, str]] = []
        pending_captures: dict[str, asyncio.Future[bytes | None]] = {}

        async def request_highres_snap(angle: str, item_hint: str = "") -> dict[str, str] | None:
            req_id = new_id("cap")
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[bytes | None] = loop.create_future()
            pending_captures[req_id] = fut
            jpg: bytes | None = None
            try:
                await ws.send_json(
                    {
                        "type": "capture_photo",
                        "request_id": req_id,
                        "angle": angle,
                        "item_hint": item_hint,
                    }
                )
                jpg = await asyncio.wait_for(fut, timeout=3.5)
            except (asyncio.TimeoutError, Exception):
                jpg = None
            finally:
                pending_captures.pop(req_id, None)

            if not jpg:
                jpg = latest_frame.get("jpeg")
            if not jpg:
                return None

            fname = f"{new_id('cam')}.jpg"
            dest = Path(UPLOADS_DIR) / fname
            dest.write_bytes(jpg)
            entry = {
                "path": str(dest),
                "url": f"/uploads/{fname}",
                "angle": angle or "photo",
            }
            staged_photos.append(entry)
            await ws.send_json(
                {
                    "type": "photo_snapped",
                    "url": entry["url"],
                    "angle": entry["angle"],
                    "item_hint": item_hint,
                    "count": len(staged_photos),
                    "photos": [{"url": p["url"], "angle": p["angle"]} for p in staged_photos],
                }
            )
            return entry

        client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options={"api_version": "v1beta"},
        )
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            system_instruction=types.Content(
                parts=[types.Part(text=LIVE_SYSTEM_INSTRUCTION)]
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=settings.live_voice
                    )
                )
            ),
            thinking_config=types.ThinkingConfig(thinking_level="low"),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=_build_live_tools(),
        )

        active_session: Any = None
        try:
            async with client.aio.live.connect(model=settings.live_model, config=config) as session:
                active_session = session
                self._active_sessions.add(session)
                await ws.send_json(
                    {
                        "type": "status",
                        "state": "listening",
                        "interaction_status": "IDLE",
                    }
                )

                async def run_tool_async(call_id: str, name: str, args: dict[str, Any]) -> None:
                    await ws.send_json(
                        {
                            "type": "status",
                            "state": "tool_running",
                            "interaction_status": "IN_PROGRESS",
                            "tool_name": name,
                        }
                    )
                    try:
                        result = await self._execute_live_tool(
                            name=name,
                            args=args,
                            ws=ws,
                            staged_photos=staged_photos,
                            request_highres_snap=request_highres_snap,
                        )
                    except Exception as exc:
                        logger.exception("Live tool %s failed", name)
                        result = {"error": str(exc)}

                    # NOTE: Do NOT set `scheduling` on FunctionResponse when thinking_level != minimal
                    await session.send_tool_response(
                        function_responses=[
                            types.FunctionResponse(
                                id=call_id,
                                name=name,
                                response=result,
                            )
                        ]
                    )

                async def client_to_gemini() -> None:
                    try:
                        while True:
                            raw = await ws.receive_text()
                            msg = json.loads(raw)
                            mtype = msg.get("type")
                            if mtype == "audio" and msg.get("data"):
                                pcm = base64.b64decode(msg["data"])
                                await session.send_realtime_input(
                                    audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                                )
                            elif mtype == "audio_end":
                                await session.send_realtime_input(audio_stream_end=True)
                            elif mtype == "video" and msg.get("data"):
                                jpg = base64.b64decode(msg["data"])
                                latest_frame["jpeg"] = jpg
                                await session.send_realtime_input(
                                    video=types.Blob(data=jpg, mime_type="image/jpeg")
                                )
                            elif mtype == "captured_photo":
                                req_id = str(msg.get("request_id") or "")
                                data_b64 = msg.get("data")
                                jpg = base64.b64decode(data_b64) if data_b64 else None
                                fut = pending_captures.get(req_id)
                                if fut and not fut.done():
                                    fut.set_result(jpg)
                                elif jpg:
                                    # Manual shutter tap from phone UI: stage photo + notify Gemini
                                    fname = f"{new_id('cam')}.jpg"
                                    dest = Path(UPLOADS_DIR) / fname
                                    dest.write_bytes(jpg)
                                    entry = {
                                        "path": str(dest),
                                        "url": f"/uploads/{fname}",
                                        "angle": str(msg.get("angle") or f"shot_{len(staged_photos)+1}"),
                                    }
                                    staged_photos.append(entry)
                                    await ws.send_json(
                                        {
                                            "type": "photo_snapped",
                                            "url": entry["url"],
                                            "angle": entry["angle"],
                                            "count": len(staged_photos),
                                            "photos": [
                                                {"url": p["url"], "angle": p["angle"]}
                                                for p in staged_photos
                                            ],
                                        }
                                    )
                                    await session.send_realtime_input(
                                        video=types.Blob(data=jpg, mime_type="image/jpeg")
                                    )
                                    await session.send_client_content(
                                        turns=types.Content(
                                            role="user",
                                            parts=[
                                                types.Part(
                                                    text=f"[Jed manually snapped high-res photo #{len(staged_photos)} for the current item.]"
                                                )
                                            ],
                                        ),
                                        turn_complete=False,
                                    )
                            elif mtype == "clear_staged":
                                staged_photos.clear()
                                await ws.send_json(
                                    {"type": "photos_cleared", "count": 0, "photos": []}
                                )
                            elif mtype == "text" and msg.get("text"):
                                await session.send_realtime_input(text=msg["text"])
                    except WebSocketDisconnect:
                        pass

                async def gemini_to_client() -> None:
                    # NOTE: In google-genai, `session.receive()` yields for a single turn and
                    # stops at `turn_complete=True`. Loop with `while True` to keep the live
                    # multi-turn conversation running until the socket closes.
                    while True:
                        got_any = False
                        async for response in session.receive():
                            got_any = True
                            tool_call = getattr(response, "tool_call", None)
                            if tool_call and getattr(tool_call, "function_calls", None):
                                for fc in tool_call.function_calls:
                                    logger.info("Live tool call: %s(%s)", fc.name, fc.args)
                                    asyncio.create_task(
                                        run_tool_async(
                                            fc.id or new_id("fc"),
                                            fc.name,
                                            dict(fc.args or {}),
                                        )
                                    )

                            sc = getattr(response, "server_content", None)
                            if not sc:
                                continue

                            if getattr(sc, "interrupted", False):
                                await ws.send_json({"type": "interrupted"})

                            in_tr = getattr(sc, "input_transcription", None)
                            if in_tr and getattr(in_tr, "text", None):
                                await ws.send_json(
                                    {
                                        "type": "transcript",
                                        "role": "user",
                                        "text": in_tr.text,
                                    }
                                )

                            out_tr = getattr(sc, "output_transcription", None)
                            if out_tr and getattr(out_tr, "text", None):
                                await ws.send_json(
                                    {
                                        "type": "transcript",
                                        "role": "assistant",
                                        "text": out_tr.text,
                                    }
                                )

                            model_turn = getattr(sc, "model_turn", None)
                            if model_turn and getattr(model_turn, "parts", None):
                                for part in model_turn.parts:
                                    inline = getattr(part, "inline_data", None)
                                    if inline and getattr(inline, "data", None):
                                        b64_audio = base64.b64encode(inline.data).decode("ascii")
                                        await ws.send_json(
                                            {
                                                "type": "audio",
                                                "data": b64_audio,
                                                "sample_rate": 24000,
                                            }
                                        )

                            istatus = getattr(sc, "interaction_status", None)
                            if istatus is not None:
                                istatus_str = str(istatus.value if hasattr(istatus, "value") else istatus)
                                await ws.send_json(
                                    {
                                        "type": "status",
                                        "state": "listening" if istatus_str == "IDLE" else "thinking",
                                        "interaction_status": istatus_str,
                                    }
                                )
                        if not got_any:
                            break

                t_in = asyncio.create_task(client_to_gemini())
                t_out = asyncio.create_task(gemini_to_client())
                done, pending = await asyncio.wait(
                    [t_in, t_out], return_when=asyncio.FIRST_COMPLETED
                )
                for p in pending:
                    p.cancel()
                for d in done:
                    if not d.cancelled() and d.exception():
                        raise d.exception()
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.exception("Voice bridge error")
            try:
                await ws.send_json({"type": "error", "message": str(exc)})
            except Exception:
                pass
        finally:
            if active_session is not None:
                self._active_sessions.discard(active_session)
            for fut in pending_captures.values():
                if not fut.done():
                    fut.set_result(None)
            pending_captures.clear()
            try:
                await ws.close()
            except Exception:
                pass

    async def _execute_live_tool(
        self,
        *,
        name: str,
        args: dict[str, Any],
        ws: WebSocket,
        staged_photos: list[dict[str, str]],
        request_highres_snap,
    ) -> dict[str, Any]:
        if name == "snap_photo":
            angle = str(args.get("angle") or f"angle_{len(staged_photos)+1}")
            item_hint = str(args.get("item_hint") or "")
            entry = await request_highres_snap(angle, item_hint)
            if not entry:
                return {
                    "snapped": False,
                    "error": "No camera frame available yet. Ask Jed to turn on his camera or point it at the item.",
                }
            return {
                "snapped": True,
                "angle": entry["angle"],
                "photo_count": len(staged_photos),
                "url": entry["url"],
            }

        if name == "clear_snapped_photos":
            count = len(staged_photos)
            staged_photos.clear()
            await ws.send_json({"type": "photos_cleared", "count": 0, "photos": []})
            return {"cleared": True, "discarded_count": count}

        if name == "start_listing_agent":
            item_name = str(args.get("item_name") or "").strip()
            note = str(args.get("note") or "Help me sell this").strip()
            combined_note = f"{item_name} — {note}" if item_name and item_name.lower() not in note.lower() else note

            if not staged_photos:
                await request_highres_snap("front", item_name)

            image_paths = [p["path"] for p in staged_photos]
            image_urls = [p["url"] for p in staged_photos]
            photo_count = len(image_paths)
            staged_photos.clear()

            item, run_id = await trigger_sell_item(
                image_paths=image_paths,
                image_urls=image_urls,
                note=combined_note,
                channel="voice",
            )
            await ws.send_json(
                {
                    "type": "photos_dispatched",
                    "item_id": item["id"],
                    "run_id": run_id,
                    "item_name": item_name or "New item",
                    "count": photo_count,
                    "photos": [],
                }
            )
            return {
                "dispatched": True,
                "item_id": item["id"],
                "run_id": run_id,
                "photo_count": photo_count,
                "message": "Dedicated Managed Agent seller pod is researching Singapore prices and listing this item in parallel.",
            }

        if name == "get_dashboard_summary":
            items = await db.list_items()
            threads = await db.list_threads()
            pending = await db.list_escalations(only_pending=True)
            pickups = await db.list_pickups()
            slots = await calendar_service.get_pickup_slots(days_ahead=3)
            return {
                "items": [
                    {
                        "id": i.id,
                        "title": i.title,
                        "status": i.status,
                        "list_price": i.list_price,
                        "target_price": i.target_price,
                        "floor_price": i.floor_price,
                        "comps_count": len(i.comps),
                    }
                    for i in items
                ],
                "active_threads": [
                    {
                        "id": t.id,
                        "item_id": t.item_id,
                        "buyer_name": t.buyer_name,
                        "status": t.status,
                        "latest_offer": t.latest_offer,
                        "agreed_price": t.agreed_price,
                        "last_message": t.messages[-1].text if t.messages else "",
                    }
                    for t in threads
                ],
                "pending_escalations": [e.model_dump() for e in pending],
                "scheduled_pickups": [p.model_dump() for p in pickups],
                "calendar_source": slots["source"],
            }

        if name == "resolve_escalation":
            decision = str(args.get("decision") or "Approve")
            note = args.get("note")
            esc_id = str(args.get("escalation_id") or "").strip()
            buyer_name = str(args.get("buyer_name") or "").strip().lower()

            if not esc_id:
                pending = await db.list_escalations(only_pending=True)
                if not pending:
                    return {"resolved": False, "error": "There are no pending approvals right now."}
                matched = None
                if buyer_name:
                    for e in pending:
                        hay = f"{e.title} {e.summary}".lower()
                        if buyer_name in hay:
                            matched = e
                            break
                if matched is None:
                    matched = pending[0]
                esc_id = matched.id

            esc, run_id = await trigger_resolve_escalation(
                escalation_id=esc_id,
                decision=decision,
                note=note,
            )
            return {
                "resolved": True,
                "escalation_id": esc["id"],
                "title": esc["title"],
                "decision": decision,
                "run_id": run_id,
            }

        if name == "delegate_to_managed_agent":
            instruction = args["instruction"]
            res = await agent_runner.run_and_wait(
                kind="voice_delegate",
                summary=instruction[:80],
                prompt=instruction,
                scope_key="voice_delegate",
                post_to_chat_channel="voice",
            )
            return res

        return {"error": f"Unknown tool: {name}"}


voice_bridge = VoiceBridgeManager()
