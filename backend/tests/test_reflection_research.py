from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from app.agent.plan_schemas import DirectPlanProposal, PlanDayProposal
from app.agent.provider import StructuredPlanOutputError
from app.domain.schemas import TripRequest
from app.tools.simulated_environment import normalize_city
from scripts import run_live_reflection_correction_retest as correction_retest
from scripts import run_live_reflection_study as gate_d
from scripts.run_live_reflection_study import (
    _apply_seed_mutation,
    _evaluate,
    _feedback,
    _initial_candidate_passes,
    _live_call,
    _load_dataset,
    _write_json,
)


def test_gate_d_dataset_is_frozen_as_four_seeded_synthetic_tasks() -> None:
    dataset, digest = _load_dataset()
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert len(dataset["cases"]) == 4
    assert len(digest) == 64
    assert "does not estimate natural model error frequency" in dataset["methodology"]["task_reuse"]


def test_gate_d_registered_seed_mutations_produce_only_generic_validator_feedback() -> None:
    dataset, _digest = _load_dataset()
    expected = {
        "reflection-excluded-city-01": "excluded_places",
        "reflection-required-stop-02": "must_visit_places",
        "reflection-date-order-03": "proposal_day_order",
        "reflection-excluded-city-04": "excluded_places",
    }
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        city_id, _city = normalize_city(request.destination or "")
        days = [
            PlanDayProposal(
                day=index + 1, date=request.start_date + timedelta(days=index), city_id=city_id
            )
            for index in range(request.days or 0)
        ]
        base = DirectPlanProposal(
            status="FEASIBLE",
            days=days,
            unknown_constraints_preserved=[
                "REAL_ROUTE_GEOMETRY",
                "LIVE_PRICE",
                "LIVE_AVAILABILITY",
            ],
            summary="Synthetic candidate.",
        )
        seeded, mutation_log = _apply_seed_mutation(base, case["seed_mutation"])
        assert seeded is not None and mutation_log["applied"] is True
        evaluation = _evaluate(request, seeded, case)
        assert expected[case["id"]] in evaluation["hard_constraint_violations"]
        feedback = _feedback(evaluation)
        assert {item["failed_check"] for item in feedback} == set(
            evaluation["hard_constraint_violations"]
        )
        assert all(set(item) == {"failed_check", "message"} for item in feedback)
        assert all(
            "destination" not in item["message"].casefold()
            and "expected" not in item["message"].casefold()
            for item in feedback
        )


def test_gate_d_each_task_has_an_independent_feasible_witness() -> None:
    dataset, _digest = _load_dataset()
    witnesses = {
        "reflection-excluded-city-01": ["rotorua", "taupo", "taupo"],
        "reflection-required-stop-02": ["wanaka", "queenstown", "queenstown"],
        "reflection-date-order-03": ["rotorua", "rotorua"],
        "reflection-excluded-city-04": ["queenstown", "dunedin", "dunedin"],
    }
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        days = [
            PlanDayProposal(
                day=index + 1, date=request.start_date + timedelta(days=index), city_id=city_id
            )
            for index, city_id in enumerate(witnesses[case["id"]])
        ]
        proposal = DirectPlanProposal(
            status="FEASIBLE",
            days=days,
            unknown_constraints_preserved=[
                "REAL_ROUTE_GEOMETRY",
                "LIVE_PRICE",
                "LIVE_AVAILABILITY",
            ],
            summary="Registered synthetic feasibility witness.",
        )
        assert _evaluate(request, proposal, case)["task_success"] is True


def test_gate_d_progress_json_serializes_decimal_budget_totals(tmp_path) -> None:
    path = tmp_path / "progress.json"

    _write_json(path, {"estimated_cost_usd": Decimal("0.001362")})

    assert json.loads(path.read_text(encoding="utf-8")) == {"estimated_cost_usd": "0.001362"}


def test_gate_d_structured_output_failure_stops_the_live_batch(monkeypatch) -> None:
    def fail_with_known_schema_error(*_args, **_kwargs):
        raise StructuredPlanOutputError(
            {"raw_response": "invalid structured payload"}, "OutputParserException"
        )

    monkeypatch.setattr(gate_d, "propose_live_plan", fail_with_known_schema_error)
    monkeypatch.setattr(gate_d.gate_b, "_run_has_unknown_or_pending_cost", lambda _run_id: False)
    monkeypatch.setattr(
        gate_d.gate_b,
        "_model_evidence",
        lambda _run_id: {"model_calls_without_provider_identifiers": 0},
    )

    dataset, _digest = _load_dataset()
    request = TripRequest.model_validate(dataset["cases"][0]["request"])
    _proposal, evidence, status, should_stop = _live_call(
        gate_d.settings, request, {}, uuid4(), "reflection_initial"
    )

    assert evidence == {"raw_response": "invalid structured payload"}
    assert status == "STRUCTURED_OUTPUT_FAILURE"
    assert should_stop is True


def test_gate_d_missing_provider_identifier_stops_the_live_batch(monkeypatch) -> None:
    monkeypatch.setattr(gate_d, "propose_live_plan", lambda *_args, **_kwargs: (object(), {}))
    monkeypatch.setattr(gate_d.gate_b, "_run_has_unknown_or_pending_cost", lambda _run_id: False)
    monkeypatch.setattr(
        gate_d.gate_b,
        "_model_evidence",
        lambda _run_id: {"model_calls_without_provider_identifiers": 1},
    )

    dataset, _digest = _load_dataset()
    request = TripRequest.model_validate(dataset["cases"][0]["request"])
    _proposal, evidence, status, should_stop = _live_call(
        gate_d.settings, request, {}, uuid4(), "reflection_initial"
    )

    assert evidence == {}
    assert status == "PROVIDER_IDENTIFIER_MISSING"
    assert should_stop is True


def test_gate_d_correction_retest_is_frozen_to_only_uncalled_cases() -> None:
    raw = correction_retest.DATASET_PATH.read_bytes()
    dataset = json.loads(raw)

    assert hashlib.sha256(raw).hexdigest() == correction_retest.DATASET_SHA256
    assert dataset["study_status"] == "REGISTERED_NOT_EXECUTED"
    assert tuple(case["id"] for case in dataset["cases"]) == correction_retest.EXPECTED_CASE_IDS
    assert dataset["correction_retest"]["prior_exposed_cases_repeated"] is False
    assert dataset["correction_retest"]["base_candidate_must_pass_before_seed"] is True
    assert dataset["model_protocol"]["batch_budget_cap_usd"] == "0.040000"
    assert dataset["model_protocol"]["per_run_budget_cap_usd"] == "0.013000"


def test_gate_d_v3_unlisted_city_mutation_guarantees_a_validator_failure() -> None:
    dataset = json.loads(correction_retest.DATASET_PATH.read_text(encoding="utf-8"))
    witnesses = {
        "reflection-date-order-03": ["rotorua", "rotorua"],
        "reflection-excluded-city-04": ["queenstown", "dunedin", "dunedin"],
    }
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        base = DirectPlanProposal(
            status="FEASIBLE",
            days=[
                PlanDayProposal(
                    day=index + 1,
                    date=request.start_date + timedelta(days=index),
                    city_id=city_id,
                )
                for index, city_id in enumerate(witnesses[case["id"]])
            ],
            unknown_constraints_preserved=[
                "REAL_ROUTE_GEOMETRY",
                "LIVE_PRICE",
                "LIVE_AVAILABILITY",
            ],
            summary="Registered synthetic feasibility witness.",
        )
        base_evaluation = _evaluate(request, base, case)
        assert _initial_candidate_passes(base_evaluation)

        seeded, mutation_log = _apply_seed_mutation(base, case["seed_mutation"])

        assert seeded is not None and mutation_log["applied"] is True
        assert seeded.days[0].city_id not in case["candidate_city_ids"]
        assert not _evaluate(request, seeded, case)["task_success"]
