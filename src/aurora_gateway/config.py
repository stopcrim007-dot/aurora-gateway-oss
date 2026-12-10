"""Application configuration loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Static GPU-station showcase strings (UX spec §3). Single source of truth:
# used by the status renderer and the sleep-mode snapshot card.
HARDWARE_SPEC = "2× AMD Radeon Instinct MI50 (gfx906 · 32 GB HBM2)"
ENGINE_NAME = "Strata Engine (ROCm custom patch)"
SNAPSHOT_CONFIG = "2× AMD Instinct MI50 (32 GB HBM2)"


class Settings(BaseSettings):
    """Runtime settings. Secrets come only from .env (chmod 600), never from code."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: str = ""
    admin_chat_id: int = 0
    node_token: str = ""
    port: int = 8085
    heartbeat_ttl: int = 120
    db_path: str = "data/aurora.db"
    # Anti-spam sliding window per chat (messages AND button taps count).
    # 20/min is comfortable for live dialogs; override via RATE_LIMIT_PER_MIN.
    rate_limit_per_min: int = 20
    tickets_per_day: int = 5
    # Optional egress proxy for Telegram API traffic (PROXY_URL env).
    # None -> direct connection via the default aiohttp session.
    proxy_url: str | None = None
    # Входящие файлы: кап, квота, retention, белый список типов
    max_incoming_bytes: int = 5 * 1024 * 1024  # 5 МБ
    incoming_quota_per_day: int = 20 * 1024 * 1024  # 20 МБ/сутки (МСК)
    incoming_retention_days: int = 7
    allowed_content_types: frozenset[str] = frozenset({
        "document", "photo", "video", "video_note", "voice", "audio", "animation", "archive"
    })
    support_email: str = "support@aurora-gateway.local"  # для предложения отправить на почту

    @model_validator(mode="before")
    @classmethod
    def _blank_values_use_defaults(cls, data: object) -> object:
        """Blank env values (``ADMIN_CHAT_ID=``) mean "unset" → field defaults.

        Without this, pydantic-settings tries to parse an empty string as int
        and the service crashes at startup (seen during VPS deploys).
        """
        if isinstance(data, dict):
            return {
                k: v
                for k, v in data.items()
                if not (isinstance(v, str) and not v.strip())
            }
        return data

    @property
    def admin_configured(self) -> bool:
        return self.admin_chat_id > 0

    @property
    def node_token_configured(self) -> bool:
        return bool(self.node_token)


@lru_cache
def get_settings() -> Settings:
    return Settings()
