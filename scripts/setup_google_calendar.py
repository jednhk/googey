#!/usr/bin/env python3
"""
One-time Google Calendar OAuth2 setup script.

Usage:
1. In Google Cloud Console -> APIs & Services -> Credentials -> Create OAuth Client ID (Desktop App).
   Enable the Google Calendar API on that project.
2. Download the client secret JSON and save it to `data/google_client_secret.json`.
3. Run: `uv run python scripts/setup_google_calendar.py`
   A browser window opens once to authorize Calendar access, and saves the refresh token
   to `data/google_calendar_token.json`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.calendar_service import CALENDAR_SCOPES  # noqa: E402
from backend.config import settings  # noqa: E402


def main() -> None:
    secrets_path = Path(settings.google_client_secrets_file)
    token_path = Path(settings.google_token_file)

    if not secrets_path.exists():
        print(f"ERROR: Client secrets file not found at {secrets_path}")
        print(
            "Download a Desktop App OAuth2 JSON from Google Cloud Console (with Google Calendar API enabled)\n"
            f"and place it at: {secrets_path}"
        )
        sys.exit(1)

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), CALENDAR_SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"SUCCESS! Saved Google Calendar OAuth token to: {token_path}")


if __name__ == "__main__":
    main()
