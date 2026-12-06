from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.tools.registry import TOOL_REGISTRY
from scripts import run_live_tool_calling_smoke as smoke


def _live_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "model_mode": "LIVE_MODEL",
        "model_provider": "OPENAI_COMPATIBLE",
        "model_name": smoke.LIVE_MODEL_CANDIDATE,
        "api_base": smoke.LIVE_API_BASE,
        "api_key": "unit-test-key",
        "max_cost_usd": Decimal("0.20"),
        "max_batch_cost_usd": Decimal("1.00"),
        "budget_batch_id": f"{smoke.LIVE_BATCH_PREFIX}unit-test",
        "model_input_usd_per_million_tokens": Decimal("0.10"),
        "model_output_usd_per_million_tokens": Decimal("0.50"),
        "model_pricing_version": "unit-test-price-card-v1",
    }
    values.update(overrides)
    return Settings(**values)


def test_fixture_mode_requires_fixture_provider_and_zero_cost_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "settings", Settings())

    assert smoke._validate_mode("fixture", None, dirty=True) is False

    with pytest.raises(ValueError, match="both model cost caps"):
        monkeypatch.setattr(smoke, "settings", Settings(max_cost_usd=Decimal("0.01")))
        smoke._validate_mode("fixture", None, dirty=False)


@pytest.mark.parametrize(
    ("approved_budget", "dirty", "message"),
    [
        (None, False, "requires --approved-batch-budget-usd"),
        (Decimal("1.01"), False, "at most USD 1.00"),
        (Decimal("1.00"), True, "clean, committed worktree"),
    ],
)
def test_live_mode_fails_closed_before_provider_configuration(
    monkeypatch: pytest.MonkeyPatch,
    approved_budget: Decimal | None,
    dirty: bool,
    message: str,
) -> None:
    monkeypatch.setattr(smoke, "settings", _live_settings())

    with pytest.raises(ValueError, match=message):
        smoke._validate_mode("live", approved_budget, dirty)


def test_live_mode_accepts_only_a_preregistered_bounded_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke, "settings", _live_settings())

    assert smoke._validate_mode("live", Decimal("1.00"), dirty=False) is True

    monkeypatch.setattr(smoke, "settings", _live_settings(max_batch_cost_usd=Decimal("1.01")))
    with pytest.raises(ValueError, match="must fit both the USD 1 pilot cap"):
        smoke._validate_mode("live", Decimal("1.00"), dirty=False)


@pytest.mark.parametrize(
    ("captured", "should_stop"),
    [
        ({"run_status": "completed", "unknown_cost_usd": "0", "reserved_cost_usd": "0"}, False),
        ({"run_status": "completed", "unknown_cost_usd": "0.01", "reserved_cost_usd": "0"}, True),
        ({"run_status": "completed", "unknown_cost_usd": "0", "reserved_cost_usd": "0.01"}, True),
        ({"run_status": "cancelled", "unknown_cost_usd": "0", "reserved_cost_usd": "0"}, True),
    ],
)
def test_live_batch_stops_after_noncompletion_or_unresolved_cost(
    captured: dict[str, object], should_stop: bool
) -> None:
    assert smoke._should_stop_live_batch(captured) is should_stop


def test_registered_smoke_dataset_has_five_unexecuted_valid_requests() -> None:
    dataset, digest = smoke._load_dataset()

    assert len(digest) == 64
    assert digest == smoke.EXPECTED_DATASET_SHA256
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert [case["status"] for case in dataset["cases"]] == ["NOT_TESTED"] * 5
    assert len({case["id"] for case in dataset["cases"]}) == 5
    assert all(TripRequest.model_validate(case["request"]) for case in dataset["cases"])
    assert all(
        set(case.get("simulation", {}).get("tool_result_injections", {})).issubset(TOOL_REGISTRY)
        for case in dataset["cases"]
    )
    assert json.loads(smoke.DATASET_PATH.read_text(encoding="utf-8"))["blind_test"] is False
