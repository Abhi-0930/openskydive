from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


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
