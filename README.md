# Googey — Autonomous Personal Selling Desk

Built for **JustBuildLah with Gemini 4 for Everyone (Singapore, Dec 2026)**.

Googey turns selling clutter on Carousell from a 30-minute chore into a 10-second handoff. Walk around your room on **Gemini 4 Live** (video + voice) or snap photos from your phone: every item you show spawns its own independent **Gemini Managed Agent** ("seller pod") that researches real Singapore market comparables, sets `List / Target / Floor` pricing, publishes the listing, haggles autonomously with buyers, escalates borderline offers for 1-tap or voice approval, and **batches pickups back-to-back on Google Calendar**.

---

## Architecture

```text
Phone / Desktop Browser (React + Vite + Tailwind)
  ├── WS /ws/voice  ──► Gemini 4 Live (`gemini-4-live`, thinking_level="low", context compression)
  │                       • Real-time camera & audio coaching ("Room Sweep")
  │                       • Remote high-res shutter tool (`snap_photo`) + multi-angle staging
  │                       • Non-blocking seller pod dispatch (`start_listing_agent`)
  │                       • Spoken rundown & voice approvals (`get_dashboard_summary`, `resolve_escalation`)
  │                       • Proactive mid-call alerts when background pods list/escalate/book
  │
  ├── WS /ws/events ◄── FastAPI EventBus (live per-card sync across phone & laptop)
  └── REST /api/*   ──► AgentRunner (per-item parallel locks: scope_key = item.id)
                          │
                          ▼
               Gemini Managed Agents (`antigravity-preview-09-2026` + `gemini-4-hydrogen`)
                 • 1 isolated remote sandbox pod per item
                 • Injects `agent_assets/AGENTS.md` + `agent_assets/skills/selling/SKILL.md`
                 • Searches real Singapore resale comps via web search
                 • Calls back over Bearer-auth Streamable HTTP `/mcp`
                          │
                          ▼
               Local / Cloud Run MCP Server (`backend/mcp_server.py`)
                 ├── SQLite state & researched comps (`backend/db.py`)
                 ├── Carousell Simulator + visible Chrome CDP adapter (`backend/marketplace/`)
                 ├── Google Calendar API with back-to-back pickup batching (`backend/calendar_service.py`)
                 └── Telegram Bot inline approvals (`backend/telegram_bot.py`)
```

## Key Features

- **Gemini 4 Live Room Sweep (`WS /ws/voice`)**: Hold up items on your phone camera, talk naturally, watch Gemini trigger high-res shutter snaps (`snap_photo`), and dispatch parallel background seller pods (`start_listing_agent`) without freezing the live call.
- **Parallel Managed Agent Seller Pods**: Every item spawns its own `antigravity-preview-09-2026` Managed Agent that identifies model & condition from photos, searches Singapore resale comps, computes `List / Target / Floor` pricing, and publishes.
- **One Panel per Active Sale**: Mobile-first Command Centre synced live to desktop, showing the 5-stage sequence (`Researching` → `Listed` → `Negotiating` → `Reserved` → `Sold`), market comps, live agent trace, and mirrored Carousell buyer chats.
- **Autonomous Haggling + Smart Escalations**: Lowball offers are countered automatically in natural local tone without revealing your floor price; near-floor offers escalate with inline `Approve / Counter / Decline` (on Web, Telegram, or by voice).
- **Google Calendar Pickup Batching**: Reads your real Google Calendar busy blocks and steers multiple buyers into adjacent back-to-back meetup windows so you only make one trip.

## Running Locally

```bash
cp .env.example .env
# Add GEMINI_API_KEY (and optional TELEGRAM_API_KEY) to .env

uv sync
cd frontend && pnpm install && pnpm build && cd ..

# Starts FastAPI + Cloudflare HTTPS quick tunnel (sets MCP_PUBLIC_URL automatically)
./scripts/dev.sh
```

Optional: Link Google Calendar by placing your Desktop App OAuth JSON at `data/google_client_secret.json` and running:

```bash
uv run python scripts/setup_google_calendar.py
```

## Deploying to Google Cloud Run

```bash
gcloud run deploy googey \
  --source . \
  --region asia-southeast1 \
  --allow-unauthenticated \
  --min-instances 1 \
  --max-instances 1 \
  --timeout 3600 \
  --set-env-vars "GEMINI_API_KEY=...,MCP_AUTH_TOKEN=..."
```

Then set `MCP_PUBLIC_URL` to the deployed Cloud Run service URL so the cloud Managed Agents call back directly into `https://<service-url>/mcp`.

## License

[MIT](LICENSE)
