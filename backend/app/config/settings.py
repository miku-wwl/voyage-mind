from __future__ import annotations

from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOYAGEMIND_",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = (
        "postgresql+psycopg://voyagemind:voyagemind@127.0.0.1:5432/voyagemind"
    )
    database_password_file: str | None = None
    model_provider: Literal["FIXTURE_MODEL", "OPENAI_COMPATIBLE"] = "FIXTURE_MODEL"
    model_name: str = "fixture-nz-travel-v1"
    api_base: str | None = None
    api_key: SecretStr | None = None
    data_mode: Literal["SIMULATED_DATA"] = "SIMULATED_DATA"
    max_steps: int = 12
    max_tool_calls: int = 8
    timeout_seconds: int = 60
    max_output_tokens: int = 1200
    max_cost_usd: Decimal = Decimal("0")
    max_batch_cost_usd: Decimal = Decimal("0")
    budget_batch_id: str = Field(default="voyagemind-default", min_length=1, max_length=120)
    model_input_usd_per_million_tokens: Decimal | None = None
    model_output_usd_per_million_tokens: Decimal | None = None
    model_pricing_version: str | None = Field(default=None, max_length=120)
    default_currency: str = "NZD"
    cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    log_level: str = "INFO"

    @property
    def database_connection_url(self) -> str:
        url = make_url(self.database_url)
        if self.database_password_file:
            try:
                password = (
                    Path(self.database_password_file)
                    .read_text(encoding="utf-8")
                    .rstrip("\r\n")
                )
            except (OSError, UnicodeError):
                raise ValueError("Configured database password file could not be read") from None
            if not password:
                raise ValueError("Configured database password file is empty")
            url = url.set(password=password)
        return url.render_as_string(hide_password=False)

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

    @field_validator("api_key")
    @classmethod
    def normalize_empty_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            return None
        return value

    @field_validator("max_steps", "max_tool_calls", "timeout_seconds", "max_output_tokens")
    @classmethod
    def validate_positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Runtime limits must be positive")
        return value

    @field_validator("max_cost_usd", "max_batch_cost_usd")
    @classmethod
    def validate_cost_caps(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0 or value > Decimal("999999.999999"):
            raise ValueError("Cost caps must be finite USD amounts between 0 and 999999.999999")
        return value

    @field_validator("model_input_usd_per_million_tokens", "model_output_usd_per_million_tokens")
    @classmethod
    def validate_token_prices(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (
            not value.is_finite() or value <= 0 or value > Decimal("999999.999999")
        ):
            raise ValueError("Configured model token prices must be finite positive USD amounts up to 999999.999999")
        return value

    @model_validator(mode="after")
    def validate_model_budget_configuration(self) -> Settings:
        prices = (self.model_input_usd_per_million_tokens, self.model_output_usd_per_million_tokens)
        if (prices[0] is None) != (prices[1] is None):
            raise ValueError("Input and output token prices must be configured together")
        if any(price is not None for price in prices) and not self.model_pricing_version:
            raise ValueError("VOYAGEMIND_MODEL_PRICING_VERSION is required when token prices are configured")
        return self


settings = Settings()
