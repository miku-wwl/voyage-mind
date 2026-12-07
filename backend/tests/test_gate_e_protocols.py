from decimal import Decimal

import pytest

from app.evaluation.gate_e_protocols import (
    GateEProtocolError,
    evaluate_gate_e_preflight,
    load_registered_protocol,
)
from scripts.run_live_memory_multiagent import (
    _exception_evidence,
    _remaining_model_calls,
    _safety_stop,
)


def test_v6_and_v7_protocols_are_registered_and_have_disjoint_new_cases() -> None:
    v6 = load_registered_protocol("GATE_E_V6_DEVELOPMENT")
    v7 = load_registered_protocol("GATE_E_V7_VALIDATION")

    v6_ids = {
        case["id"]
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in v6.dataset[key]
    }
    v7_ids = {
        case["id"]
        for key in ("multiagent_scenarios", "memory_scenarios")
        for case in v7.dataset[key]
    }
    assert v6.protocol["status"] == "REGISTERED_NOT_EXECUTED"
    assert v7.protocol["status"] == "REGISTERED_NOT_EXECUTED"
    assert v6_ids.isdisjoint(v7_ids)
    assert v6_ids.issubset(set(v7.protocol["history_exclusions"]))
    assert Decimal(v6.protocol["batch_cap_usd"]) == Decimal("0.030000")
    assert Decimal(v7.protocol["batch_cap_usd"]) == Decimal("0.070000")


def test_gate_e_v5_cannot_be_selected_by_the_new_runner() -> None:
    with pytest.raises(GateEProtocolError, match="not registered"):
        load_registered_protocol("voyagemind-v2.0-memory-multiagent-live-v5-supervisor-output-key")


def test_gate_e_preflight_enforces_phase_balance_cumulative_and_duplicate_gates() -> None:
    protocol = load_registered_protocol("GATE_E_V7_VALIDATION").protocol
    passed = evaluate_gate_e_preflight(
        protocol,
        cumulative_estimate_usd=Decimal("0.230264"),
        cumulative_reserved_usd=Decimal("0"),
        cumulative_unknown_usd=Decimal("0"),
        phase_held_usd=Decimal("0.011699"),
        available_balance_usd_equivalent=Decimal("0.577"),
        batch_already_exists=False,
        output_already_exists=False,
    )
    assert passed["passed"] is True
    assert passed["phase_remaining_before_batch_usd"] == "0.108301"

    blocked = evaluate_gate_e_preflight(
        protocol,
        cumulative_estimate_usd=Decimal("0.230264"),
        cumulative_reserved_usd=Decimal("0.000100"),
        cumulative_unknown_usd=Decimal("0"),
        phase_held_usd=Decimal("0.060001"),
        available_balance_usd_equivalent=Decimal("0.139999"),
        batch_already_exists=True,
        output_already_exists=True,
    )
    assert blocked["passed"] is False
    assert blocked["blockers"] == [
        "CUMULATIVE_RESERVED_OR_UNKNOWN_COST",
        "GATE_E_PHASE_REMAINING_CAP_EXCEEDED",
        "TWO_TIMES_BATCH_BALANCE_CUSHION_NOT_MET",
        "FORMAL_BATCH_ALREADY_EXISTS",
        "VERSIONED_OUTPUT_ALREADY_EXISTS",
    ]


def test_accounted_business_failure_keeps_independent_arms_eligible() -> None:
    record = {
        "run_status": "failed",
        "model_call_evidence": {
            "model_calls": 1,
            "attempts": [
                {
                    "attempt_id": "attempt-1",
                    "input_tokens": 40,
                    "output_tokens": 7,
                    "status": "ESTIMATED",
                }
            ],
            "provider_call_identifiers": [
                {
                    "attempt_id": "attempt-1",
                    "provider_request_id": "request-1",
                    "provider_response_id": "response-1",
                }
            ],
        },
    }
    batch = {"reserved_cost_usd": "0", "unknown_cost_usd": "0"}
    assert _safety_stop(record, batch) == (False, None)


def test_exception_evidence_scrubs_secret_values_and_keeps_trace_hash() -> None:
    evidence = _exception_evidence(RuntimeError("authorization: Bearer abcdefghijklmnop"))

    assert evidence["secret_scrubbed"] is True
    assert "abcdefghijklmnop" not in evidence["message"]
    assert "[REDACTED]" in evidence["message"]
    assert len(evidence["traceback_sha256"]) == 64


def test_registered_model_call_limit_is_shared_across_individual_arms() -> None:
    protocol = {"maximum_model_calls": 50}

    assert _remaining_model_calls(protocol, {"attempt_count": 44}) == 6
    assert _remaining_model_calls(protocol, {"attempt_count": 50}) == 0
    assert _remaining_model_calls(protocol, {"attempt_count": 53}) == 0
