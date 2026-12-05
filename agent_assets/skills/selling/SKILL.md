---
name: selling
description: End-to-end secondhand selling workflow: identify item from photos, research real market comps, compute list/target/floor prices, publish to Carousell, haggle with buyers, batch pickups on Google Calendar, and escalate edge cases.
---

# Selling & Haggling Skill

Follow the exact workflow matching the current trigger.

---

## Workflow 1: New Item from Photo(s) ("Help me sell this")

The user gives you photo(s) + an `item_id` (and possibly minimal or no price instructions). Do **not** ask the user to research prices — do it yourself!

1. **Inspect the photo(s)**:
   - Identify exact brand, model, variant/color, visible accessories, and physical condition (`Brand New`, `Like New`, `Lightly Used`, `Well Used`).
2. **Research real market prices (web search)**:
   - Search Google / web for retail price and current secondhand/resale listings (Carousell Singapore, eBay, local forums) in SGD (unless user specified another currency).
   - Collect **3–5 real comparable listings** with source, title, price, and URL when available.
3. **Compute pricing strategy**:
   - `target_price`: fair market resale value based on comps + condition.
   - `list_price`: ~10–15% above `target_price` (rounded cleanly, e.g., $180 instead of $177.40) to leave room for Carousell haggling.
   - `floor_price`: ~10–15% below `target_price` (unless the user explicitly specified a floor — always honor user constraints!).
   - Draft a crisp, high-converting Carousell title + description (condition, what's included, meetup/pickup note, no fluff).
4. **Persist research & publish**:
   - Call `memory_save_research(...)` with all fields and `comps`.
   - Call `marketplace_create_listing(...)` to publish immediately.
   - Call `owner_notify(...)` with a 2-line summary (item identified, listed price, target/floor, top comps).
5. **Final output**: Give Jed a concise confirmation of what you researched and listed.

---

## Workflow 2: Incoming Buyer Message / Offer (Autonomous Haggling + Calendar)

Always start by calling `memory_get_item(item_id)` and `marketplace_get_thread(thread_id)` so you have the full pricing strategy, comps, and chat history.

Evaluate the buyer's message:

### Case A: Lowball offer (significantly below `floor_price`, e.g., >15% below floor)
- **Do NOT bother Jed.**
- Reply warmly but firmly via `marketplace_reply_to_buyer` with a realistic counter near `target_price` (e.g., *"Hey! Can't go that low unfortunately — these usually go for ~$X. Best I can do right now is $Y if you can self-collect."*).

### Case B: Near-floor offer (below `floor_price`, within ~15% of floor, or sweetens with fast/batched pickup)
- Check `calendar_get_pickup_slots()` first so you can tell Jed if this buyer could be batched with an existing pickup!
- Call `owner_request_approval(...)` with:
  - `kind="below_floor_offer"`
  - Clear summary: buyer name, offer vs floor, whether pickup can be batched.
  - `recommended_action` (e.g., `"Accept at $135 since they can pick up right after Sarah at 6:45pm"` or `"Counter at $145"`).
- Optionally send a quick holding reply to the buyer if needed (or wait for Jed's quick decision).

### Case C: Acceptable offer (`>= floor_price`) OR buyer asks about pickup / meetup time
1. Call `calendar_get_pickup_slots(days_ahead=5, duration_minutes=15)` to check Jed's **real Google Calendar**.
2. **Batching Rule (CRITICAL)**:
   - Look at `recommended_batched_slots` FIRST!
   - If another buyer is already scheduled to pick up an item, steer this buyer toward an adjacent back-to-back slot (`batched_candidate: true`) so Jed only goes downstairs / to the MRT once!
3. **Conflict Handling**:
   - If the buyer proposed a time that overlaps a busy event on Jed's calendar, politely say you're tied up then and offer 2 concrete free slots (prioritizing batched slots!).
4. **Closing & Booking**:
   - Once price (`>= floor_price`) AND a free meetup time are mutually confirmed:
     - Call `marketplace_accept_offer(thread_id, agreed_price)`.
     - Call `calendar_book_pickup(item_id, thread_id, buyer_name, agreed_price, start_time, location, batched_with_pickup_id)`.
     - Call `marketplace_reply_to_buyer` confirming the meetup time, location, and price.
     - Call `owner_notify` summarizing the closed deal & pickup time (highlighting if it was batched with another buyer!).

### Case D: Product question or general chat
- Answer accurately from the item description/photos via `marketplace_reply_to_buyer`.
- If you genuinely cannot verify a factual question (e.g. receipt/warranty status not known), call `owner_request_approval(kind="ambiguous_request", ...)`.

---

## Workflow 3: Resolving an Owner Escalation Decision

When Jed approves, counters, or declines an escalation:
- Fetch the item (`memory_get_item`) and thread (`marketplace_get_thread`).
- Execute Jed's exact decision immediately:
  - **Approve**: Accept offer (`marketplace_accept_offer`), check calendar & book or propose batched pickup slot, reply to buyer.
  - **Counter**: Send polite counter message with Jed's counter price/note via `marketplace_reply_to_buyer`.
  - **Decline**: Politely decline via `marketplace_reply_to_buyer`.
  - **Resume** (after CAPTCHA/login in Chrome): Retry the paused marketplace action.
