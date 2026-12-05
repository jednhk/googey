from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
from pathlib import Path
from typing import Any

from google import genai

from backend.config import AGENT_ASSETS_DIR, settings
from backend.db import db, new_id
from backend.events import event_bus
from backend.models import utc_now_iso

logger = logging.getLogger(__name__)


def _read_asset(rel_path: str) -> str:
    return (AGENT_ASSETS_DIR / rel_path).read_text(encoding="utf-8")


def _encode_image_part(path_str: str) -> dict[str, Any] | None:
    p = Path(path_str)
    if not p.exists():
        return None
    mime, _ = mimetypes.guess_type(str(p))
    if not mime or not mime.startswith("image/"):
        mime = "image/jpeg"
    data = base64.b64encode(p.read_bytes()).decode("utf-8")
    return {"type": "image", "data": data, "mime_type": mime}


class AgentRunner:
    """
    Runs Gemini Managed Agents (`antigravity-preview-09-2026` + `gemini-4-neon`),
    streams reasoning thoughts & tool calls live to EventBus, and serializes runs per scope key.
    """

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._active_runs: dict[str, dict[str, Any]] = {}
        self._credential_ready: bool = False
        self._last_credential_token: str | None = None

    def _client(self) -> genai.Client:
        return genai.Client(
            api_key=settings.gemini_api_key,
            http_options={"api_version": "v1beta", "timeout": 90000},
        )

    def get_active_runs(self) -> list[dict[str, Any]]:
        return list(self._active_runs.values())

    def _lock_for(self, scope_key: str) -> asyncio.Lock:
        if scope_key not in self._locks:
            self._locks[scope_key] = asyncio.Lock()
        return self._locks[scope_key]

    def _ensure_mcp_credential_sync(self, client: genai.Client) -> bool:
        """Store/update the write-only bearer credential for our /mcp server in Managed Agents Credentials API."""
        if self._credential_ready and self._last_credential_token == settings.mcp_auth_token:
            return True
        if not settings.mcp_auth_token:
            return False
        try:
            try:
                client.credentials.delete(id=settings.mcp_credential_id)
            except Exception:
                pass
            client.credentials.create(
                id=settings.mcp_credential_id,
                type="bearer_token",
                token=settings.mcp_auth_token,
            )
            self._credential_ready = True
            self._last_credential_token = settings.mcp_auth_token
            logger.info("Registered Managed Agents MCP credential '%s'", settings.mcp_credential_id)
            return True
        except Exception as exc:
            logger.warning(
                "Could not register Managed Agents credential (%s); falling back to inline header.",
                exc,
            )
            return False

    def _build_mcp_tool(self, use_credential: bool) -> list[dict[str, Any]]:
        base_url = settings.mcp_public_url.strip().rstrip("/")
        if not base_url:
            return []
        mcp_url = base_url if base_url.endswith("/mcp") else f"{base_url}/mcp"
        tool: dict[str, Any] = {
            "type": "mcp_server",
            "name": "googey",
            "url": mcp_url,
        }
        if use_credential:
            tool["credential"] = settings.mcp_credential_id
        elif settings.mcp_auth_token:
            tool["headers"] = {"Authorization": f"Bearer {settings.mcp_auth_token}"}
        return [tool]

    def _build_environment(self) -> dict[str, Any]:
        agents_md = _read_asset("AGENTS.md")
        selling_skill = _read_asset("skills/selling/SKILL.md")
        return {
            "type": "remote",
            "sources": [
                {
                    "type": "inline",
                    "target": ".agents/AGENTS.md",
                    "content": agents_md,
                },
                {
                    "type": "inline",
                    "target": ".agents/skills/selling/SKILL.md",
                    "content": selling_skill,
                },
            ],
        }

    def enqueue(
        self,
        *,
        kind: str,
        summary: str,
        prompt: str,
        image_paths: list[str] | None = None,
        scope_key: str = "global",
        post_to_chat_channel: str | None = None,
    ) -> str:
        run_id = new_id("run")
        asyncio.create_task(
            self._execute_serialized(
                run_id=run_id,
                kind=kind,
                summary=summary,
                prompt=prompt,
                image_paths=image_paths or [],
                scope_key=scope_key,
                post_to_chat_channel=post_to_chat_channel,
            )
        )
        return run_id

    async def run_and_wait(
        self,
        *,
        kind: str,
        summary: str,
        prompt: str,
        image_paths: list[str] | None = None,
        scope_key: str = "global",
        post_to_chat_channel: str | None = None,
    ) -> dict[str, Any]:
        run_id = new_id("run")
        return await self._execute_serialized(
            run_id=run_id,
            kind=kind,
            summary=summary,
            prompt=prompt,
            image_paths=image_paths or [],
            scope_key=scope_key,
            post_to_chat_channel=post_to_chat_channel,
        )

    async def _execute_serialized(
        self,
        *,
        run_id: str,
        kind: str,
        summary: str,
        prompt: str,
        image_paths: list[str],
        scope_key: str,
        post_to_chat_channel: str | None,
    ) -> dict[str, Any]:
        lock = self._lock_for(scope_key)
        async with lock:
            run_meta = {
                "run_id": run_id,
                "kind": kind,
                "summary": summary,
                "scope_key": scope_key,
                "started_at": utc_now_iso(),
            }
            self._active_runs[run_id] = run_meta
            await event_bus.publish(
                "run.started",
                title=summary,
                detail=f"Managed Agent ({settings.managed_agent_model}) started",
                payload=run_meta,
                run_id=run_id,
            )

            if not settings.gemini_api_key:
                err = "GEMINI_API_KEY is not configured in .env"
                return await self._finish_error(run_id, err, scope_key)

            if not settings.mcp_public_url.strip():
                logger.warning(
                    "MCP_PUBLIC_URL is empty! Managed Agent will run without remote /mcp tools. "
                    "Start `cloudflared tunnel --url http://localhost:%d` and set MCP_PUBLIC_URL.",
                    settings.port,
                )

            loop = asyncio.get_running_loop()
            try:
                output_text = await asyncio.wait_for(
                    asyncio.to_thread(
                        self._stream_interaction_sync,
                        loop,
                        run_id,
                        scope_key,
                        prompt,
                        image_paths,
                    ),
                    timeout=110.0,
                )
            except asyncio.TimeoutError:
                logger.warning("Managed Agent run %s timed out after 110s", run_id)
                return await self._finish_error(
                    run_id, "Agent run timed out — tap again to retry.", scope_key
                )
            except Exception as exc:
                logger.exception("Managed Agent run %s failed", run_id)
                return await self._finish_error(run_id, str(exc), scope_key)
            finally:
                self._active_runs.pop(run_id, None)

            if post_to_chat_channel and output_text:
                chat_msg = await db.add_chat_message(
                    role="assistant",
                    channel=post_to_chat_channel,
                    text=output_text,
                )
                await event_bus.publish(
                    "chat.message",
                    title="Proxy replied",
                    detail=output_text[:180],
                    payload={"message": chat_msg.model_dump()},
                    run_id=run_id,
                    persist=False,
                )

            await event_bus.publish(
                "run.completed",
                title=f"Finished: {summary}",
                detail=output_text[:240],
                payload={"run_id": run_id, "scope_key": scope_key, "output_text": output_text},
                run_id=run_id,
            )
            return {"run_id": run_id, "status": "completed", "output_text": output_text}

    async def _finish_error(self, run_id: str, error: str, scope_key: str = "") -> dict[str, Any]:
        self._active_runs.pop(run_id, None)
        await event_bus.publish(
            "run.failed",
            title="Agent run failed",
            detail=error,
            payload={"run_id": run_id, "scope_key": scope_key, "error": error},
            run_id=run_id,
        )
        return {"run_id": run_id, "status": "failed", "error": error}

    def _emit_from_thread(
        self,
        loop: asyncio.AbstractEventLoop,
        event_type: str,
        *,
        title: str,
        detail: str = "",
        payload: dict[str, Any] | None = None,
        run_id: str,
        persist: bool = True,
    ) -> None:
        asyncio.run_coroutine_threadsafe(
            event_bus.publish(
                event_type,
                title=title,
                detail=detail,
                payload=payload,
                run_id=run_id,
                persist=persist,
            ),
            loop,
        )

    def _stream_interaction_sync(
        self,
        loop: asyncio.AbstractEventLoop,
        run_id: str,
        scope_key: str,
        prompt: str,
        image_paths: list[str],
    ) -> str:
        client = self._client()
        use_cred = self._ensure_mcp_credential_sync(client)
        tools = self._build_mcp_tool(use_cred)

        input_parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for path_str in image_paths:
            part = _encode_image_part(path_str)
            if part is not None:
                input_parts.append(part)

        kwargs: dict[str, Any] = {
            "agent": settings.managed_agent_base,
            "agent_config": {
                "type": "antigravity",
                "model": settings.managed_agent_model,
            },
            "input": input_parts if len(input_parts) > 1 else prompt,
            "environment": self._build_environment(),
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools

        stream = client.interactions.create(**kwargs)

        text_chunks: list[str] = []
        thought_buf: list[str] = []
        final_output: str | None = None

        for ev in stream:
            etype = getattr(ev, "event_type", "")

            if etype == "step.start":
                step = getattr(ev, "step", None)
                stype = getattr(step, "type", "") if step else ""
                if stype in ("mcp_server_tool_call", "function_call", "google_search_call"):
                    tname = getattr(step, "name", None) or stype
                    args = getattr(step, "arguments", None) or {}
                    self._emit_from_thread(
                        loop,
                        "agent.tool_call",
                        title=f"Calling {tname}",
                        detail=str(args)[:200],
                        payload={"tool_name": tname, "arguments": args, "scope_key": scope_key},
                        run_id=run_id,
                    )
                elif stype == "code_execution_call":
                    self._emit_from_thread(
                        loop,
                        "agent.tool_call",
                        title="Running sandbox code",
                        detail="Executing script inside Managed Agent sandbox",
                        payload={"tool_name": "code_execution", "scope_key": scope_key},
                        run_id=run_id,
                    )

            elif etype == "step.delta":
                delta = getattr(ev, "delta", None)
                dtype = getattr(delta, "type", "") if delta else ""
                if dtype == "text":
                    t = getattr(delta, "text", "") or ""
                    if t:
                        text_chunks.append(t)
                elif dtype == "thought_summary":
                    ts = getattr(delta, "text", "") or getattr(delta, "summary", "") or ""
                    if ts:
                        thought_buf.append(str(ts))
                        if len("".join(thought_buf)) >= 80 or "\n" in str(ts):
                            snippet = "".join(thought_buf).strip()
                            thought_buf.clear()
                            if snippet:
                                self._emit_from_thread(
                                    loop,
                                    "agent.thought",
                                    title="Agent thinking",
                                    detail=snippet[:280],
                                    payload={"text": snippet, "scope_key": scope_key},
                                    run_id=run_id,
                                    persist=False,
                                )

            elif etype == "step.stop":
                if thought_buf:
                    snippet = "".join(thought_buf).strip()
                    thought_buf.clear()
                    if snippet:
                        self._emit_from_thread(
                            loop,
                            "agent.thought",
                            title="Agent thinking",
                            detail=snippet[:280],
                            payload={"text": snippet, "scope_key": scope_key},
                            run_id=run_id,
                            persist=False,
                        )

            elif etype == "interaction.completed":
                inter = getattr(ev, "interaction", None)
                if inter is not None and getattr(inter, "output_text", None):
                    final_output = inter.output_text

        return (final_output or "".join(text_chunks)).strip()


agent_runner = AgentRunner()
