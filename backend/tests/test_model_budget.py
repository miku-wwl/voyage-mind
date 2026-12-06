import math
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.agent.budget import conservative_input_token_estimate, estimated_cost_for_tokens
from app.agent.provider import (
    _extract_provider_request_id,
    _extract_token_usage,
    _strip_provider_response_headers,
    live_model,
)
from app.config.settings import Settings


def test_cost_estimates_are_rounded_up_and_include_reservation_margin() -> None:
    input_price = Decimal("0.15")
    output_price = Decimal("0.60")

    actual = estimated_cost_for_tokens(1_000, 500, input_price, output_price, reservation=False)
    reserved = estimated_cost_for_tokens(1_000, 500, input_price, output_price, reservation=True)

    assert actual == Decimal("0.000450")
    assert reserved == Decimal("0.000563")


def test_input_estimate_counts_utf8_payload_and_protocol_headroom() -> None:
    payload = {"text": "Auckland → Wānaka"}
    encoded_bytes = len('{"text": "Auckland → Wānaka"}'.encode("utf-8"))

    estimate = conservative_input_token_estimate(payload)

    assert estimate == math.ceil(encoded_bytes * 1.25) + 512


@pytest.mark.parametrize("value", [Decimal("-0.01"), Decimal("NaN"), Decimal("Infinity")])
def test_cost_caps_must_be_finite_and_non_negative(value: Decimal) -> None:
    with pytest.raises(ValidationError):
        Settings(max_cost_usd=value)


def test_model_prices_must_be_configured_as_a_versioned_pair() -> None:
    with pytest.raises(ValidationError):
        Settings(
            model_input_usd_per_million_tokens=Decimal("0.15"),
            model_output_usd_per_million_tokens=None,
            model_pricing_version=None,
        )

    with pytest.raises(ValidationError):
        Settings(
            model_input_usd_per_million_tokens=Decimal("0.15"),
            model_output_usd_per_million_tokens=Decimal("0.60"),
            model_pricing_version=None,
        )


def test_live_cost_caps_remain_zero_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOYAGEMIND_MAX_COST_USD", "0")
    monkeypatch.setenv("VOYAGEMIND_MAX_BATCH_COST_USD", "0")
    config = Settings()

    assert config.max_cost_usd == Decimal("0")
    assert config.max_batch_cost_usd == Decimal("0")


def test_live_model_is_blocked_by_zero_budget_and_has_no_hidden_retries() -> None:
    disabled = Settings(
        model_provider="OPENAI_COMPATIBLE",
        api_base="https://api.example.test/v1",
        api_key="x",
        max_cost_usd=Decimal("0"),
        max_batch_cost_usd=Decimal("0"),
    )
    with pytest.raises(RuntimeError, match="per-run model cost cap is USD 0"):
        live_model(disabled)

    configured = Settings(
        model_provider="OPENAI_COMPATIBLE",
        model_name="offline-test-model",
        api_base="https://api.example.test/v1",
        api_key="x",
        max_cost_usd=Decimal("1"),
        max_batch_cost_usd=Decimal("2"),
        model_input_usd_per_million_tokens=Decimal("0.15"),
        model_output_usd_per_million_tokens=Decimal("0.60"),
        model_pricing_version="offline-rate-card-v1",
    )

    assert live_model(configured).max_retries == 0
    assert live_model(configured).include_response_headers is True


def test_blank_api_key_is_not_treated_as_configured() -> None:
    assert Settings(api_key="").api_key is None


def test_database_password_file_is_resolved_into_url(tmp_path) -> None:
    password_file = tmp_path / "db-password"
    password_file.write_text("x\n", encoding="utf-8")
    config = Settings(
        database_url="postgresql+psycopg://voyagemind@localhost:5432/voyagemind",
        database_password_file=str(password_file),
    )

    assert make_url(config.database_connection_url).password == "x"


@pytest.mark.parametrize("metadata", [None, [], "not-a-mapping"])
def test_malformed_response_metadata_does_not_break_usage_extraction(metadata: object) -> None:
    assert _extract_token_usage(SimpleNamespace(response_metadata=metadata)) is None


def test_provider_request_id_extraction_keeps_only_the_correlation_id() -> None:
    response = SimpleNamespace(
        response_metadata={
            "headers": {
                "X-Request-ID": "req-safe-correlation-id",
                "authorization": "must-not-be-recorded",
            }
        }
    )

    assert _extract_provider_request_id(response) == "req-safe-correlation-id"
    assert _extract_provider_request_id(
        SimpleNamespace(response_metadata={"headers": {"x-other-id": "not-a-request-id"}})
    ) is None


def test_provider_request_id_is_extracted_from_provider_errors() -> None:
    assert _extract_provider_request_id(SimpleNamespace(request_id="req-error-correlation-id")) == (
        "req-error-correlation-id"
    )


def test_provider_response_headers_are_removed_before_checkpointing() -> None:
    response = SimpleNamespace(
        response_metadata={
            "headers": {"x-request-id": "req-safe-correlation-id", "x-provider-debug": "private"},
            "finish_reason": "stop",
        }
    )

    _strip_provider_response_headers(response)

    assert response.response_metadata == {"finish_reason": "stop"}
