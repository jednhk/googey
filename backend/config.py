from __future__ import annotations

import secrets
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
AGENT_ASSETS_DIR = ROOT_DIR / "agent_assets"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core Gemini API
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    managed_agent_base: str = "antigravity-preview-09-2026"
    managed_agent_model: str = "gemini-4-hydrogen"
    managed_agent_id: str = "googey-personal-proxy"
    live_model: str = "gemini-4-live"
    live_voice: str = "Aoede"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "*"

    # Public HTTPS URL for Managed Agent -> local /mcp callback (set via cloudflared/ngrok)
    mcp_public_url: str = ""
    mcp_auth_token: str = Field(default_factory=lambda: secrets.token_urlsafe(24))
    mcp_credential_id: str = "googey-mcp-auth"

    # Marketplace adapter: "simulator" (default, stage-proof) or "carousell_chrome" (visible local Chrome CDP)
    marketplace_mode: Literal["simulator", "carousell_chrome"] = "simulator"
    chrome_cdp_url: str = "http://127.0.0.1:9222"
    carousell_base_url: str = "https://www.carousell.sg"

    # Telegram
    telegram_api_key: str = Field(default="", alias="TELEGRAM_API_KEY")
    telegram_chat_id: str = ""

    # Google Calendar OAuth2
    google_client_secrets_file: str = str(DATA_DIR / "google_client_secret.json")
    google_token_file: str = str(DATA_DIR / "google_calendar_token.json")
    google_calendar_id: str = "primary"
    default_timezone: str = "Asia/Singapore"
    default_pickup_location: str = "Lobby / nearby MRT (confirm with seller)"

    # Storage
    db_path: str = str(DATA_DIR / "googey.db")

    def ensure_dirs(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
