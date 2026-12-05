#!/usr/bin/env bash
set -euo pipefail

# Launches a VISIBLE Chrome window with a persistent profile & CDP on port 9222.
# Log into your Carousell account in this window (and complete any CAPTCHA yourself).
# Then set MARKETPLACE_MODE=carousell_chrome in .env or via PATCH /api/settings.

PROFILE_DIR="$(cd "$(dirname "$0")/.." && pwd)/data/chrome_profile"
mkdir -p "$PROFILE_DIR"

CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [[ ! -x "$CHROME_BIN" ]]; then
  echo "Google Chrome not found at $CHROME_BIN"
  exit 1
fi

echo "Launching Chrome with remote debugging on http://127.0.0.1:9222 ..."
echo "Profile dir: $PROFILE_DIR"
exec "$CHROME_BIN" \
  --remote-debugging-port=9222 \
  --user-data-dir="$PROFILE_DIR" \
  "https://www.carousell.sg"
