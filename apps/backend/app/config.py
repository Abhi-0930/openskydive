import ipaddress
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    """Backend settings, read from OPENSKYDIVE_* environment variables or a .env file."""

    model_config = SettingsConfigDict(
        env_prefix="OPENSKYDIVE_",
        # Repo-root .env first, then a backend-local one overrides it.
        env_file=("../../.env", ".env"),
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    auth_token: SecretStr = Field(min_length=16)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_dir: Path = Path("logs")
    handshake_timeout_s: float = Field(default=5.0, gt=0)
    # Set by the desktop app: exit when our stdin pipe closes (i.e. the parent process died).
    exit_on_stdin_eof: bool = False

    ollama_url: str = "http://127.0.0.1:11434"
    # Preselected vision model; the user can pick another in the app. None = pick in the app.
    vision_model: str | None = None
    # Screenshots go to the model server. Off-machine servers need this explicit opt-in.
    allow_remote_models: bool = False
    # Run the automation browser without a window (tests/CI).
    browser_headless: bool = False
    # Which agent-proposed actions need your OK first: "risky" (launches, Enter/Delete, hotkeys,
    # submits, anything the model marks consequential) or "all". There is no "none".
    agent_confirm: Literal["risky", "all"] = "risky"
    # Screenshot width the agent sends to the model: smaller is faster, larger reads more detail.
    agent_image_width: int = Field(default=1024, ge=480, le=1920)

    # Local speech models (downloaded into voice_data_dir; see README).
    voice_data_dir: Path = Path("data/voice")
    whisper_model: str = "base.en"
    whisper_language: str | None = "en"  # None = auto-detect (multilingual models only)
    piper_voice: str = "en_US-lessac-medium"

    # Optional cloud model (Claude). Empty = not offered. It is used only when chosen AND the
    # "cloud" permission is on; credentials come from ANTHROPIC_API_KEY or `ant auth login`.
    cloud_model: str = "claude-opus-5-5"
    # Optional Groq model (fast, free tier); key from the GROQ_API_KEY environment variable.
    groq_model: str = "qwen/qwen3.8-27b"

    # Android phone control through Google's adb (winget install Google.PlatformTools).
    adb_path: str = "adb"

    @model_validator(mode="after")
    def _remote_models_need_consent(self) -> "Settings":
        host = urlsplit(self.ollama_url).hostname or ""
        if not _is_loopback(host) and not self.allow_remote_models:
            raise ValueError(
                f"ollama_url {self.ollama_url!r} is off this machine; screenshots would leave it."
                " Set OPENSKYDIVE_ALLOW_REMOTE_MODELS=1 to allow."
            )
        return self
