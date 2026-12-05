#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PORT="${PORT:-8000}"

if [[ -z "${MCP_PUBLIC_URL:-}" ]] && command -v cloudflared >/dev/null 2>&1; then
  echo "Starting Cloudflare quick tunnel to http://127.0.0.1:${PORT} ..."
  TUNNEL_LOG="$(mktemp)"
  # Isolate from any pre-existing ~/.cloudflared/config.yml named-tunnel ingress rules
  HOME="$(mktemp -d)" cloudflared tunnel --url "http://127.0.0.1:${PORT}" --no-autoupdate >"$TUNNEL_LOG" 2>&1 &
  TUNNEL_PID=$!
  trap 'kill "$TUNNEL_PID" 2>/dev/null || true; rm -f "$TUNNEL_LOG"' EXIT

  for _ in $(seq 1 30); do
    URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$TUNNEL_LOG" | head -n 1 || true)"
    if [[ -n "$URL" ]]; then
      export MCP_PUBLIC_URL="$URL"
      echo "Public App URL: ${MCP_PUBLIC_URL}"
      echo "Public MCP URL: ${MCP_PUBLIC_URL}/mcp"
      break
    fi
    sleep 0.5
  done
fi

uv run uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --reload --reload-dir backend
