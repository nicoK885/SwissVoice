"""Application settings, loaded from environment variables and an optional `.env` file.

All settings use the `SWISSVOICE_` prefix except `OPENAI_API_KEY`, which keeps the
conventional name so existing shell setups work unchanged.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

DEFAULT_PROMPT_STANDARD_GERMAN = (
    "Die Aufnahme ist auf Schweizerdeutsch gesprochen. Gib den Inhalt in "
    "Schweizer Hochdeutsch wieder, mit korrekter Gross- und Kleinschreibung, "
    "Satzzeichen und Schweizer Rechtschreibung (ss statt ß)."
)
DEFAULT_PROMPT_SWISS_GERMAN = (
    "Wörtlichi Transkription uf Schwiizerdütsch, so wie's gseit wird. "
    "Zum Biispiel: Grüezi mitenand, wie gaht's eu hüt?"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SWISSVOICE_",
        env_file=(REPO_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Server -------------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8000
    # Binding to a non-loopback address without an access token is refused
    # unless this is explicitly set. See docs/IPHONE_ACCESS.md.
    allow_insecure_bind: bool = False
    access_token: SecretStr | None = None
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    serve_frontend: bool = True
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"
    log_level: str = "INFO"

    # --- Storage ------------------------------------------------------------
    data_dir: Path = REPO_ROOT / "data"
    database_url: str | None = None
    # Audio is deleted after transcription unless retention is enabled.
    retain_audio: bool = False
    # 0 keeps history until the user deletes it.
    history_retention_days: int = Field(default=0, ge=0)

    # --- Audio limits -------------------------------------------------------
    max_recording_seconds: float = Field(default=120.0, gt=0, le=1800)
    # OpenAI's transcription endpoint accepts files up to 25 MB.
    max_upload_bytes: int = Field(default=25 * 1024 * 1024, gt=0)

    # --- Transcription ------------------------------------------------------
    default_language: str = "de"
    provider_timeout_seconds: float = Field(default=180.0, gt=0)
    max_context_hint_chars: int = Field(default=500, ge=0)

    # OpenAI
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_API_KEY", "SWISSVOICE_OPENAI_API_KEY"),
    )
    openai_model: str = "gpt-4o-transcribe"
    openai_base_url: str | None = None
    openai_max_retries: int = Field(default=2, ge=0, le=5)
    openai_prompt_standard_german: str = DEFAULT_PROMPT_STANDARD_GERMAN
    openai_prompt_swiss_german: str = DEFAULT_PROMPT_SWISS_GERMAN

    # Local Whisper (faster-whisper / CTranslate2)
    whisper_enabled: bool = True
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = Field(default=0, ge=0)
    whisper_beam_size: int = Field(default=5, ge=1, le=10)
    whisper_vad_filter: bool = True
    whisper_download_root: Path = REPO_ROOT / "models"
    whisper_prompt_standard_german: str = DEFAULT_PROMPT_STANDARD_GERMAN
    whisper_prompt_swiss_german: str = DEFAULT_PROMPT_SWISS_GERMAN

    # Optional text-only suggestions using the owner's Claude Code subscription.
    claude_enabled: bool = False
    claude_command: str = "claude"
    claude_timeout_seconds: float = Field(default=60.0, gt=0, le=300)

    # Deterministic fake providers for automated tests and demos.
    # Never enable in normal use: they do not recognise speech.
    enable_fixture_providers: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("access_token", "openai_api_key", mode="after")
    @classmethod
    def _empty_secret_is_none(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            return None
        return value

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'swissvoice.db').as_posix()}"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def is_loopback_host(self) -> bool:
        if self.host in {"localhost"}:
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False

    def check_bind_safety(self) -> str | None:
        """Return an error message if the configured bind address is unsafe."""
        if self.is_loopback_host() or self.allow_insecure_bind:
            return None
        if self.access_token is None:
            return (
                f"Refusing to bind to {self.host} without SWISSVOICE_ACCESS_TOKEN. "
                "Keep the default 127.0.0.1 and use an authenticated HTTPS proxy "
                "(see docs/IPHONE_ACCESS.md), or set SWISSVOICE_ACCESS_TOKEN."
            )
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
