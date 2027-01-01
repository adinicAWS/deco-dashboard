"""Configuration loaded from environment variables only (Req 4.1)."""
from __future__ import annotations

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid.

    The message names the offending settings and never includes their values.
    """


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    deco_host: str = Field(min_length=1)
    deco_username: SecretStr = Field(min_length=1)
    deco_password: SecretStr = Field(min_length=1)
    poll_interval_seconds: float = Field(default=5, gt=0)
    node_refresh_seconds: float = Field(default=60, ge=0)  # 0 turns the Deco unit lookup off
    data_dir: str = Field(default="data", min_length=1)  # holds the usage history database
    usage_retention_days: int = Field(default=365, ge=0)  # 0 turns usage recording off
    bind_host: str = "0.0.0.0"
    port: int = Field(default=8088, ge=1, le=65535)


def load_settings() -> Settings:
    """Load Settings from the environment, failing fast with names only."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        missing: list[str] = []
        invalid: list[str] = []
        for err in exc.errors():
            name = str(err["loc"][0]).upper() if err["loc"] else "UNKNOWN"
            target = missing if err["type"] == "missing" or err["type"].startswith("string_too_short") else invalid
            if name not in target:
                target.append(name)
        parts = []
        if missing:
            parts.append("Missing required setting(s): " + ", ".join(missing))
        if invalid:
            parts.append("Invalid setting(s): " + ", ".join(invalid))
        raise ConfigError(". ".join(parts)) from None
