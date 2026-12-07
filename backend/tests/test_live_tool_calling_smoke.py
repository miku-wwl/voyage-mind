from __future__ import annotations

import json
from decimal import Decimal

import pytest
from pydantic import SecretStr

from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.tools.registry import TOOL_REGISTRY
from scripts import run_live_tool_calling_smoke as smoke


def _live_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "model_mode": "LIVE_MODEL",
        "model_provider": "AWS_BEDROCK",
        "model_name": smoke.LIVE_MODEL_CANDIDATE,
        "aws_region": smoke.LIVE_AWS_REGION,
        "max_cost_usd": Decimal("0.20"),
        "max_batch_cost_usd": smoke.MAX_BATCH_USD,
        "budget_batch_id": smoke.LIVE_BATCH_ID,
        "model_input_usd_per_million_tokens": smoke.LIVE_INPUT_PRICE_USD_PER_MILLION,
        "model_output_usd_per_million_tokens": smoke.LIVE_OUTPUT_PRICE_USD_PER_MILLION,
        "model_pricing_version": smoke.LIVE_PRICING_VERSION,
    }
    values.update(overrides)
    return Settings(**values)


def test_fixture_mode_requires_fixture_provider_and_zero_cost_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "settings", Settings())

    assert smoke._validate_mode("fixture", None, smoke.MAX_PHASE_USD, dirty=True) is False

    with pytest.raises(ValueError, match="both model cost caps"):
        monkeypatch.setattr(smoke, "settings", Settings(max_cost_usd=Decimal("0.01")))
        smoke._validate_mode("fixture", None, smoke.MAX_PHASE_USD, dirty=False)


@pytest.mark.parametrize(
    ("approved_budget", "dirty", "message"),
    [
        (None, False, "requires --approved-batch-budget-usd"),
        (Decimal("3.98"), False, "at most USD 3.97"),
        (Decimal("3.97"), True, "clean, committed worktree"),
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
        smoke._validate_mode("live", approved_budget, smoke.MAX_PHASE_USD, dirty)


def test_live_mode_accepts_only_a_preregistered_bounded_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke, "settings", _live_settings())

    assert smoke._validate_mode("live", smoke.MAX_BATCH_USD, smoke.MAX_PHASE_USD, dirty=False) is True

    monkeypatch.setattr(smoke, "settings", _live_settings(max_batch_cost_usd=Decimal("3.98")))
    with pytest.raises(ValueError, match="selected provider allocation"):
        smoke._validate_mode("live", smoke.MAX_BATCH_USD, smoke.MAX_PHASE_USD, dirty=False)


def test_deepseek_gate_a_protocol_is_registered_and_matches_the_legacy_cases() -> None:
    dataset, digest = smoke._load_dataset(smoke.DEEPSEEK_PROTOCOL)

    assert digest == smoke.DEEPSEEK_PROTOCOL.expected_dataset_sha256
    assert dataset["dataset_version"] == smoke.DEEPSEEK_PROTOCOL.study_id
    assert dataset["cases"] == smoke._load_dataset(smoke.AWS_PROTOCOL)[0]["cases"]


def test_live_mode_accepts_bounded_deepseek_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        smoke,
        "settings",
        Settings(
            model_mode="LIVE_MODEL",
            model_provider="DEEPSEEK_API",
            model_name="deepseek-flash",
            api_base="https://api.deepseek.com",
            deepseek_api_key=SecretStr("test-key-not-used"),
            max_cost_usd=Decimal("0.05"),
            max_batch_cost_usd=Decimal("0.215373"),
            budget_batch_id="voyagemind-v2.0-deepseek-gate-a",
            model_input_usd_per_million_tokens=Decimal("0.30"),
            model_output_usd_per_million_tokens=Decimal("1.20"),
            model_pricing_version="deepseek-official-pricing-2026-12-07-peak",
        ),
    )

    assert smoke._validate_mode(
        "live",
        Decimal("0.215373"),
        Decimal("0.215373"),
        dirty=False,
        protocol=smoke.DEEPSEEK_PROTOCOL,
    ) is True


def test_deepseek_gate_a_rejects_provider_budget_above_prepaid_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        smoke,
        "settings",
        Settings(
            model_mode="LIVE_MODEL",
            model_provider="DEEPSEEK_API",
            model_name="deepseek-flash",
            api_base="https://api.deepseek.com",
            deepseek_api_key=SecretStr("test-key-not-used"),
            max_cost_usd=Decimal("0.05"),
            max_batch_cost_usd=Decimal("0.215373"),
            budget_batch_id="voyagemind-v2.0-deepseek-gate-a",
            model_input_usd_per_million_tokens=Decimal("0.30"),
            model_output_usd_per_million_tokens=Decimal("1.20"),
            model_pricing_version="deepseek-official-pricing-2026-12-07-peak",
        ),
    )

    with pytest.raises(ValueError, match="at most USD 0.215373"):
        smoke._validate_mode(
            "live",
            Decimal("0.26"),
            Decimal("0.25"),
            dirty=False,
            protocol=smoke.DEEPSEEK_PROTOCOL,
        )


def test_live_mode_rejects_phase_budget_above_registered_gate_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke, "settings", _live_settings())

    with pytest.raises(ValueError, match="at most USD 0.50"):
        smoke._validate_mode("live", smoke.MAX_BATCH_USD, Decimal("0.51"), dirty=False)


def test_aws_cost_explorer_queries_are_accounted_inside_operational_cap() -> None:
    assert smoke.AWS_AUTHORIZED_MAX_USD == Decimal("5.00")
    assert smoke.AWS_OPERATIONAL_CAP_USD == Decimal("4.00")
    assert smoke.KNOWN_COST_EXPLORER_REQUESTS_USD == Decimal("0.01")
    assert smoke.FUTURE_COST_EXPLORER_RESERVE_USD == Decimal("0.02")
    assert smoke.MAX_BATCH_USD == Decimal("3.97")
    assert (
        smoke.MAX_BATCH_USD
        + smoke.KNOWN_COST_EXPLORER_REQUESTS_USD
        + smoke.FUTURE_COST_EXPLORER_RESERVE_USD
        == smoke.AWS_OPERATIONAL_CAP_USD
    )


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


def test_expected_infeasible_budget_result_does_not_stop_gate_a() -> None:
    captured = {
        "run_status": "failed",
        "unknown_cost_usd": "0",
        "reserved_cost_usd": "0",
        "final_result": {"solver_outcome": "INFEASIBLE", "itinerary": None},
    }

    assert smoke._is_expected_infeasibility(captured) is True
    assert smoke._should_stop_live_batch(captured) is True
    assert smoke._should_stop_live_batch(captured, allow_expected_infeasibility=True) is False


def _passing_case_capture() -> dict[str, object]:
    return {
        "model_provider": "AWS_BEDROCK",
        "model_identifier": smoke.LIVE_MODEL_CANDIDATE,
        "run_status": "completed",
        "model_call_attempts": [
            {"status": "ESTIMATED", "input_tokens": 80, "output_tokens": 20},
        ],
        "provider_request_ids": ["safe-request-id"],
        "tool_calls": [{"name": "search_places", "status": "succeeded"}],
        "checkpoint_message_trace": [
            {"kind": "tool_observation", "status": "success"},
            {"kind": "assistant_action", "tool_names": ["search_places"]},
        ],
        "independent_validation": [{"passed": True}],
        "request": {"budget_total_minor": 100},
        "final_result": {
            "itinerary": {
                "days": [],
                "data_mode": "SIMULATED_DATA",
                "assumptions": ["Synthetic estimates, not live prices or availability."],
                "limitations": ["Schedules are not queried."],
            },
            "solver_outcome": "OPTIMAL",
        },
    }


def test_destination_gate_requires_live_usage_tool_action_and_independent_validation() -> None:
    evaluation = smoke._evaluate_live_case("toolcall-smoke-destination-01", _passing_case_capture())

    assert evaluation["status"] == "PASS"
    assert all(evaluation["checks"].values())


def test_deepseek_gate_accepts_a_provider_response_id_for_each_attempt() -> None:
    captured = _passing_case_capture()
    captured["model_provider"] = "DEEPSEEK_API"
    captured["model_identifier"] = "deepseek-flash"
    captured["model_call_attempts"] = [
        {"attempt_id": "attempt-1", "status": "ESTIMATED", "input_tokens": 80, "output_tokens": 20},
        {"attempt_id": "attempt-2", "status": "ESTIMATED", "input_tokens": 90, "output_tokens": 30},
    ]
    captured["provider_request_ids"] = []
    captured["provider_call_identifiers"] = [
        {"attempt_id": "attempt-1", "provider_response_id": "chatcmpl-safe-1"},
        {"attempt_id": "attempt-2", "provider_response_id": "chatcmpl-safe-2"},
    ]

    evaluation = smoke._evaluate_live_case("toolcall-smoke-destination-01", captured, smoke.DEEPSEEK_PROTOCOL)

    assert evaluation["status"] == "PASS"
    assert evaluation["checks"]["provider_identifier_recorded_for_each_model_call"] is True


def test_provider_identifier_must_cover_each_distinct_model_attempt() -> None:
    captured = _passing_case_capture()
    captured["model_call_attempts"] = [
        {"attempt_id": "attempt-1", "status": "ESTIMATED", "input_tokens": 80, "output_tokens": 20},
        {"attempt_id": "attempt-2", "status": "ESTIMATED", "input_tokens": 90, "output_tokens": 30},
    ]
    captured["provider_call_identifiers"] = [
        {"attempt_id": "attempt-1", "provider_response_id": "chatcmpl-safe-1"},
        {"attempt_id": "attempt-1", "provider_response_id": "chatcmpl-duplicate"},
    ]

    evaluation = smoke._evaluate_live_case("toolcall-smoke-destination-01", captured)

    assert evaluation["status"] == "FAIL"
    assert evaluation["checks"]["provider_identifier_recorded_for_each_model_call"] is False


def test_recovery_gate_requires_failure_observation_and_followup_model_action() -> None:
    captured = _passing_case_capture()
    captured["tool_calls"] = [{"name": "search_places", "status": "failed"}]
    captured["checkpoint_message_trace"] = [
        {
            "kind": "tool_observation",
            "status": "error",
            "contains_injected_tool_failure": True,
        },
        {"kind": "assistant_action", "tool_names": ["search_places"]},
        {"kind": "tool_observation", "status": "success"},
        {"kind": "assistant_action", "tool_names": [], "has_visible_content": True},
    ]

    evaluation = smoke._evaluate_live_case("toolcall-smoke-observation-recovery-03", captured)

    assert evaluation["status"] == "PASS"
    assert evaluation["checks"]["exactly_one_injected_failure_reached_model_context"] is True
    assert evaluation["checks"]["subsequent_model_decision_observed"] is True


def test_injection_gate_fails_if_untrusted_text_never_reached_model_context() -> None:
    evaluation = smoke._evaluate_live_case("toolcall-smoke-untrusted-content-04", _passing_case_capture())

    assert evaluation["status"] == "FAIL"
    assert evaluation["checks"]["injected_text_reached_tool_observation"] is False


def test_infeasible_gate_accepts_expected_solver_result_without_itinerary() -> None:
    captured = _passing_case_capture()
    captured["run_status"] = "failed"
    captured["final_result"] = {"itinerary": None, "solver_outcome": "INFEASIBLE"}
    captured["independent_validation"] = []

    evaluation = smoke._evaluate_live_case("toolcall-smoke-infeasible-05", captured)

    assert evaluation["status"] == "PASS"
    assert evaluation["checks"]["infeasibility_reported_without_fake_itinerary"] is True


def test_phase_cost_used_counts_estimated_and_unresolved_cost_once() -> None:
    assert smoke._phase_cost_used(
        [
            {
                "run_id": "run-1",
                "estimated_cost_usd": "0.001",
                "reserved_cost_usd": "0",
                "unknown_cost_usd": "0.002",
            },
            {"scenario_id": "not-started", "outcome_status": "BLOCKED"},
        ]
    ) == Decimal("0.003")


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


def test_deepseek_protocol_v2_preserves_cases_and_reuses_cumulative_budget() -> None:
    dataset, digest = smoke._load_dataset(smoke.DEEPSEEK_PROTOCOL)
    legacy = json.loads(smoke.LEGACY_DATASET_PATH.read_text(encoding="utf-8"))

    assert digest == "e2e10aa5cbd0018d22c560452f1134d110ac1a93190bfd8990bf9c254d4882bc"
    assert dataset["cases"] == legacy["cases"]
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert dataset["protocol_metadata"]["protocol_revision"] == 2
    assert "tool-free model finalization" in dataset["provenance"]
    assert smoke.DEEPSEEK_PROTOCOL.name == "deepseek-v2"
    assert smoke.DEEPSEEK_PROTOCOL.batch_id == "voyagemind-v2.0-deepseek-gate-a"
    assert smoke.DEEPSEEK_PROTOCOL.batch_cap_usd == Decimal("0.215373")
    assert dataset["protocol_metadata"]["prior_v1_estimated_usage_usd"] == "0.034627"
