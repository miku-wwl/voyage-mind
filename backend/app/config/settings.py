from __future__ import annotations

from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

LIVE_MODEL_PROVIDERS = frozenset({"OPENAI_COMPATIBLE", "DEEPSEEK_API", "LOCAL_MODEL", "AWS_BEDROCK"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOYAGEMIND_",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    database_url: str = (
        "postgresql+psycopg://voyagemind:voyagemind@127.0.0.1:5432/voyagemind"
    )
    database_password_file: str | None = None
    model_mode: Literal["FIXTURE_MODEL", "LIVE_MODEL"] = "FIXTURE_MODEL"
    model_provider: Literal["FIXTURE_MODEL", "OPENAI_COMPATIBLE", "DEEPSEEK_API", "LOCAL_MODEL", "AWS_BEDROCK"] = "FIXTURE_MODEL"
    model_name: str = "fixture-nz-travel-v1"
    api_base: str | None = None
    api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DEEPSEEK_API_KEY", "VOYAGEMIND_DEEPSEEK_API_KEY"),
    )
    embedding_model_path: Path | None = None
    aws_region: str | None = None
    data_mode: Literal["SIMULATED_DATA", "STATIC_REFERENCE_DATA", "LIVE_READ_ONLY_DATA"] = "SIMULATED_DATA"
    live_data_enabled: bool = False
    live_provider_timeout_seconds: int = 8
    browser_allowed_origins: list[str] = Field(default_factory=list)
    max_steps: int = 12
    max_tool_calls: int = 8
    timeout_seconds: int = 60
    planning_deadline_seconds: float = Field(default=120, gt=0, le=900)
    evaluation_deadline_seconds: float = Field(default=240, gt=0, le=1800)
    agent_step_deadline_seconds: float = Field(default=75, gt=0, le=300)
    tool_deadline_seconds: float = Field(default=20, gt=0, le=120)
    worker_drain_seconds: float = Field(default=8, ge=0, le=25)
    cancellation_grace_seconds: float = Field(default=5, gt=0, le=30)
    max_output_tokens: int = 1200
    solver_time_limit_seconds: float = 2.0
    solver_workers: int = 1
    solver_random_seed: int = 0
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

    @field_validator(
        "max_steps",
        "max_tool_calls",
        "timeout_seconds",
        "max_output_tokens",
        "live_provider_timeout_seconds",
    )
    @classmethod
    def validate_positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Runtime limits must be positive")
        return value

    @field_validator("solver_time_limit_seconds")
    @classmethod
    def validate_solver_time_limit(cls, value: float) -> float:
        if not 0 < value <= 10:
            raise ValueError("Solver time limit must be greater than zero and at most 10 seconds")
        return value

    @field_validator("solver_workers")
    @classmethod
    def validate_solver_workers(cls, value: int) -> int:
        if not 1 <= value <= 4:
            raise ValueError("Solver worker count must be between 1 and 4")
        return value

    @field_validator("solver_random_seed")
    @classmethod
    def validate_solver_random_seed(cls, value: int) -> int:
        if not 0 <= value <= 2_147_483_647:
            raise ValueError("Solver random seed must be a non-negative 32-bit integer")
        return value

    @field_validator("browser_allowed_origins")
    @classmethod
    def validate_browser_allowed_origins(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            parsed = urlparse(value)
            if (
                parsed.scheme != "http"
                or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Browser origins must be explicit loopback HTTP origins only")
            origin = f"http://{parsed.netloc}"
            if origin not in normalized:
                normalized.append(origin)
        return normalized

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
            not value.is_finite() or value < 0 or value > Decimal("999999.999999")
        ):
            raise ValueError("Configured model token prices must be finite non-negative USD amounts up to 999999.999999")
        return value

    @model_validator(mode="after")
    def validate_model_budget_configuration(self) -> Settings:
        prices = (self.model_input_usd_per_million_tokens, self.model_output_usd_per_million_tokens)
        if (prices[0] is None) != (prices[1] is None):
            raise ValueError("Input and output token prices must be configured together")
        if any(price is not None for price in prices) and not self.model_pricing_version:
            raise ValueError("VOYAGEMIND_MODEL_PRICING_VERSION is required when token prices are configured")
        if any(price == 0 for price in prices if price is not None) and self.model_provider != "LOCAL_MODEL":
            raise ValueError("Zero token prices are allowed only for LOCAL_MODEL mode")
        provider_for_mode = {
            "FIXTURE_MODEL": "FIXTURE_MODEL",
            "LIVE_MODEL": "OPENAI_COMPATIBLE",
        }
        model_mode_explicit = "model_mode" in self.model_fields_set
        model_provider_explicit = "model_provider" in self.model_fields_set
        if model_mode_explicit and model_provider_explicit:
            if (self.model_mode == "FIXTURE_MODEL") != (self.model_provider == "FIXTURE_MODEL"):
                raise ValueError("VOYAGEMIND_MODEL_MODE conflicts with legacy VOYAGEMIND_MODEL_PROVIDER")
        elif model_mode_explicit:
            self.model_provider = provider_for_mode[self.model_mode]  # type: ignore[assignment]
        else:
            self.model_mode = (
                "FIXTURE_MODEL" if self.model_provider == "FIXTURE_MODEL" else "LIVE_MODEL"
            )
        return self


def live_provider_configuration_blockers(settings: Settings) -> list[str]:
    """Return safe, non-secret reasons a configured provider cannot be invoked."""
    if settings.model_provider == "FIXTURE_MODEL":
        return []

    blockers: list[str] = []
    if settings.model_provider == "OPENAI_COMPATIBLE":
        if not settings.api_key:
            blockers.append("VOYAGEMIND_API_KEY is not configured.")
        if not settings.api_base:
            blockers.append("VOYAGEMIND_API_BASE is not configured.")
    elif settings.model_provider == "DEEPSEEK_API":
        if not settings.deepseek_api_key:
            blockers.append("DEEPSEEK_API_KEY is not configured.")
    elif settings.model_provider == "LOCAL_MODEL":
        if not settings.api_base:
            blockers.append("VOYAGEMIND_API_BASE is not configured for the local model.")
    elif settings.model_provider == "AWS_BEDROCK":
        if not settings.aws_region:
            blockers.append("VOYAGEMIND_AWS_REGION is not configured.")

    if settings.max_cost_usd <= 0:
        blockers.append("The per-run model cost cap is USD 0.")
    if settings.max_batch_cost_usd <= 0:
        blockers.append("The shared batch model cost cap is USD 0.")
    if (
        settings.model_input_usd_per_million_tokens is None
        or settings.model_output_usd_per_million_tokens is None
        or not settings.model_pricing_version
    ):
        blockers.append("A versioned input/output token price card is not configured.")
    return blockers


settings = Settings()
