# Googey Backend ↔ Web UI Contract

> **Base URL (local dev):** `http://localhost:8000`
> **WebSocket Base URL:** `ws://localhost:8000`
> **Interactive OpenAPI docs:** `http://localhost:8000/docs`
> **Uploaded photos served at:** `http://localhost:8000/uploads/<filename>`

This document defines the exact REST and WebSocket contract for the **Googey** personal proxy backend (powered by **Gemini Managed Agents** + **Gemini 4 Live** + **Google Calendar** + **Telegram**).

---

## Suggested UI Views (for Demo Impact)

1. **Command Center (Owner View)**
   - **Drop Zone / Sell Card**: Drag/drop or snap item photo(s) + optional note (default: *"Help me sell this"*).
   - **Inventory Grid / List**: Each item card shows photo, title, researched price comps, `list_price` / `target_price` / `floor_price`, status (`researching` → `listed` → `negotiating` → `reserved` → `sold`), and link to active buyer threads.
   - **Escalations / Approvals Tray**: Highlighted cards when the agent needs a human decision (e.g., offer slightly below floor, schedule conflict, or Carousell CAPTCHA/login needed in Chrome), with one-click `Approve`, `Counter`, `Decline` (plus optional custom note).
   - **Pickup Schedule**: Upcoming Google Calendar pickups, clearly showing **batched** back-to-back pickups (`batched_with_pickup_id`).
   - **Live Agent Feed**: Real-time stream from `WS /ws/events` showing `agent.thought`, `agent.tool_call` (`google_search`, `marketplace_*`, `calendar_*`), and state updates.
   - **Owner Chat**: Text + photo chat with the proxy.
2. **Voice + Camera Orb (`WS /ws/voice`)**
   - Push-to-talk or open-mic orb powered by **Gemini 4 Live** (`gemini-4-live`).
   - Optional live webcam preview: hold up an item and say *"Help me sell this"* — UI streams periodic JPEG frames (~1 fps) while mic is active.
   - Displays live state (`listening`, `thinking`, `speaking`, `tool_running`) + input/output transcripts.
   - Can play a subtle ambient thinking sound when `status === "tool_running"` or `interaction_status === "IN_PROGRESS"`.
3. **Carousell Buyer Simulator Tab (Demo Tab)**
   - Lets the presenter act as multiple buyers (e.g., *Marcus (Lowballer)*, *Sarah (Thursday 7pm)*, *Alex (Near-floor offer)*) browsing the agent's live listings and sending messages/offers in real time — every message immediately wakes up the Managed Agent to negotiate!

---

## REST Endpoints

### 1. Health & Full Dashboard Snapshot

#### `GET /api/health`
Returns service readiness.
```json
{
  "ok": true,
  "marketplace_mode": "simulator",
  "calendar_connected": true,
  "telegram_connected": true,
  "mcp_public_url": "https://xxx.trycloudflare.com"
}
```

#### `GET /api/state`
Returns the entire hydrated dashboard state (`DashboardState`) on initial load or reconnect:
```json
{
  "marketplace_mode": "simulator",
  "calendar_connected": true,
  "telegram_connected": true,
  "mcp_public_url": "https://xxx.trycloudflare.com",
  "items": [ /* ItemRecord[] */ ],
  "threads": [ /* BuyerThread[] (with nested messages[]) */ ],
  "escalations": [ /* EscalationRecord[] */ ],
  "pickups": [ /* PickupRecord[] */ ],
  "chat_history": [ /* ChatMessage[] */ ],
  "activity": [ /* ActivityEvent[] (most recent first) */ ],
  "active_runs": [
    { "run_id": "run_1234", "kind": "sell_item", "summary": "Researching & listing item", "started_at": "..." }
  ]
}
```

---

### 2. Selling Items (Photo → Auto-Research → List)

#### `POST /api/items/sell`
`Content-Type: multipart/form-data`

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `files` | `File[]` | Yes (1+) | One or more photos of the item (`image/jpeg`, `image/png`, `image/webp`) |
| `note` | `string` | No | Optional user note (defaults to `"Help me sell this"`) |

**Response (`202 Accepted`):**
```json
{
  "item": { /* ItemRecord with status: "researching" */ },
  "run_id": "run_ab12cd34"
}
```
The Managed Agent runs asynchronously: identifies the item from the photos, searches the web for market comps, saves pricing strategy (`list_price`, `target_price`, `floor_price`, `comps`), and posts the listing. Progress streams live over `WS /ws/events`.

---

### 3. Owner Text/Photo Chat

#### `POST /api/chat`
`Content-Type: application/json`
```json
{
  "text": "What's the status on my keyboard?",
  "channel": "web"
}
```
**Response (`202 Accepted`):**
```json
{
  "message": { /* ChatMessage */ },
  "run_id": "run_ef56gh78"
}
```
The agent's reply is saved to `chat_history` and pushed via `WS /ws/events` as `chat.message`.

---

### 4. Escalations & Human-in-the-Loop Approvals

#### `POST /api/escalations/{escalation_id}/resolve`
`Content-Type: application/json`
```json
{
  "decision": "Approve",
  "note": "Only if they can pick up at 6:45pm with the other buyer"
}
```
- `decision`: One of the escalation's `options` (e.g., `"Approve"`, `"Counter"`, `"Decline"`, `"Resume"`).
- **Response (`200 OK`):**
```json
{
  "escalation": { /* EscalationRecord with status: "resolved" */ },
  "run_id": "run_90ij12kl"
}
```
Resolving an escalation immediately wakes the Managed Agent to execute the owner's decision (send the buyer message, book the calendar slot, etc.).

---

### 5. Marketplace / Buyer Simulator Endpoints

#### `GET /api/marketplace/listings`
Returns all active items currently listed (`status` in `["listed", "negotiating", "reserved", "sold"]`).

#### `POST /api/marketplace/listings/{item_id}/message`
Simulates a buyer sending a chat message (and optional offer) on a listing. Immediately triggers the Managed Agent to evaluate the message, haggle, check Google Calendar, or escalate.

`Content-Type: application/json`
```json
{
  "buyer_name": "Marcus",
  "buyer_handle": "@marcus_sg",
  "text": "Hi bro, $90 fast deal tonight?",
  "offer_price": 90,
  "thread_id": null
}
```
**Response (`202 Accepted`):**
```json
{
  "thread": { /* BuyerThread */ },
  "message": { /* BuyerMessage */ },
  "run_id": "run_34mn56op"
}
```

---

### 6. Settings, Calendar & Demo Reset

#### `GET /api/calendar/slots?days=5`
Returns upcoming Google Calendar busy blocks and suggested free pickup windows (marking any slots adjacent to existing pickups as `batched_candidate: true`).

#### `PATCH /api/settings`
```json
{
  "marketplace_mode": "simulator",
  "default_pickup_location": "Tanjong Pagar MRT Exit A"
}
```

#### `POST /api/demo/reset`
Clears SQLite demo tables (`items`, `threads`, `buyer_messages`, `escalations`, `pickups`, `chat_history`, `activity_log`) for a clean demo run.

---

## WebSocket 1: Live Events (`WS /ws/events`)

Server pushes JSON envelopes for every real-time event:
```json
{
  "id": "act_1234abcd",
  "run_id": "run_ab12cd34",
  "type": "agent.tool_call",
  "title": "Researching market prices",
  "detail": "google_search: Sony WH-1000XM5 Carousell Singapore price",
  "payload": { "...": "..." },
  "created_at": "2026-12-05T03:30:00Z"
}
```

### Event `type` Catalog
| `type` | When it fires | Key `payload` fields |
| :--- | :--- | :--- |
| `run.started` | Managed Agent run begins | `{ run_id, kind, summary }` |
| `run.completed` | Managed Agent run finishes | `{ run_id, output_text }` |
| `run.failed` | Managed Agent run errors | `{ run_id, error }` |
| `agent.thought` | Model reasoning summary chunk | `{ text }` |
| `agent.tool_call` | Managed Agent invokes a tool (web search, MCP, etc.) | `{ tool_name, arguments }` |
| `agent.tool_result` | Tool returns a result | `{ tool_name, summary }` |
| `item.created` | New item created (`researching`) | `{ item: ItemRecord }` |
| `item.updated` | Research saved, listed, or status changed | `{ item: ItemRecord }` |
| `thread.updated` | Thread status/offer changed | `{ thread: BuyerThread }` |
| `message.new` | New buyer or agent message in a thread | `{ thread_id, item_id, message: BuyerMessage }` |
| `escalation.created` | Agent pings user for approval / CAPTCHA | `{ escalation: EscalationRecord }` |
| `escalation.resolved` | User resolved escalation (Web, Telegram, or Voice) | `{ escalation: EscalationRecord }` |
| `pickup.booked` | Google Calendar pickup event created | `{ pickup: PickupRecord }` |
| `chat.message` | New owner ↔ proxy chat message | `{ message: ChatMessage }` |
| `state.reset` | Demo data reset | `{}` |

---

## WebSocket 2: Gemini 4 Live Voice + Camera (`WS /ws/voice`)

Bidirectional real-time voice + camera stream bridged to `gemini-4-live` (`thinking_level="low"`, non-blocking async tools).

### Client → Server Messages (JSON)
1. **Mic audio chunk** (16kHz, 16-bit signed PCM, mono, base64):
   ```json
   { "type": "audio", "data": "<base64-pcm-16khz>" }
   ```
2. **End of speech / Push-to-Talk release** (optional Hybrid VAD signal):
   ```json
   { "type": "audio_end" }
   ```
3. **Camera frame** (JPEG base64, send ~1 fps while camera is open — backend also caches the latest frame so `sell_item_from_camera` can forward a crisp photo to the Managed Agent!):
   ```json
   { "type": "video", "data": "<base64-jpeg>" }
   ```
4. **Text fallback inside voice session**:
   ```json
   { "type": "text", "text": "Give me a status update" }
   ```

### Server → Client Messages (JSON)
1. **Spoken audio chunk** (24kHz, 16-bit signed PCM, mono, base64):
   ```json
   { "type": "audio", "data": "<base64-pcm-24khz>", "sample_rate": 24000 }
   ```
2. **Barge-in / Interruption** (immediately clear audio playback queue!):
   ```json
   { "type": "interrupted" }
   ```
3. **Transcriptions**:
   ```json
   { "type": "transcript", "role": "user", "text": "Help me sell this keyboard" }
   { "type": "transcript", "role": "assistant", "text": "Got it, I see your Keychron Q1. Let me research prices and list it now." }
   ```
4. **Voice Session Status** (drive orb animation & optional ambient thinking chime!):
   ```json
   {
     "type": "status",
     "state": "idle | listening | thinking | speaking | tool_running",
     "interaction_status": "IN_PROGRESS | IDLE",
     "tool_name": "sell_item_from_camera"
   }
   ```
5. **Error**:
   ```json
   { "type": "error", "message": "..." }
   ```

---

## Data Types Reference

- **`ItemRecord.status`**: `"researching" | "listed" | "negotiating" | "reserved" | "sold" | "cancelled"`
- **`BuyerThread.status`**: `"active" | "offer_pending" | "escalated" | "scheduled" | "accepted" | "declined" | "closed"`
- **`EscalationRecord.kind`**: `"below_floor_offer" | "ambiguous_request" | "captcha_or_login" | "schedule_conflict" | "approval" | "info"`
- **`PickupRecord.batched_with_pickup_id`**: Non-null when the agent clustered this pickup adjacent to another buyer's pickup!
