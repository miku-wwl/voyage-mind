from __future__ import annotations

from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlparse

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOYAGEMIND_",
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = (
        "postgresql+psycopg://voyagemind:voyagemind@127.0.0.1:5432/voyagemind"
    )
    model_provider: Literal["FIXTURE_MODEL", "OPENAI_COMPATIBLE"] = "FIXTURE_MODEL"
    model_name: str = "fixture-nz-travel-v1"
    api_base: str | None = None
    api_key: SecretStr | None = None
    data_mode: Literal["SIMULATED_DATA"] = "SIMULATED_DATA"
    max_steps: int = 12
    max_tool_calls: int = 8
    timeout_seconds: int = 60
    max_output_tokens: int = 1200
    max_cost_usd: float = 0.0
    default_currency: str = "NZD"
    cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    log_level: str = "INFO"

    @field_validator("api_base")
    @classmethod
    def validate_api_base(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("VOYAGEMIND_API_BASE must be an origin plus an optional path")
        if parsed.scheme not in {"http", "https"}:
            raise ValueError("VOYAGEMIND_API_BASE must use HTTP or HTTPS")
        host = parsed.hostname.lower()
        if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Unencrypted model endpoints are allowed only on loopback")
        try:
            address = ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_loopback and not address.is_global:
            raise ValueError("Private and reserved model endpoint addresses are not allowed")
        return value.rstrip("/")

    @field_validator("max_steps", "max_tool_calls", "timeout_seconds", "max_output_tokens")
    @classmethod
    def validate_positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Runtime limits must be positive")
        return value


settings = Settings()
