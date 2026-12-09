from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.strategies import strategy_catalog
from app.api.services import _run_fixture_evaluation_scenario
from app.config.settings import Settings
from app.domain.schemas import PlanningStrategy, TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.dspy_optimization import build_dspy_optimization_plan
from app.main import app
from app.persistence.db import get_db
from app.planning.assessment import derive_feasibility_statuses, transport_availability_requested
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary
from scripts.evaluate_planning_research import (
    candidate_constraint_check,
    execute_scenario,
    has_hard_constraint_violation,
)


def test_original_reference_dataset_is_frozen() -> None:
    dataset = load_dataset("nz-reference-v1")

    assert len(dataset["scenarios"]) == 30
    assert dataset_sha256("nz-reference-v1") == (
        "cf4a61789e464532757592074fbacb476e6ba54592b13c8c9e538a378cfebf0f"
    )


def test_planning_research_dataset_has_disjoint_splits_and_auditable_labels() -> None:
    dataset = load_dataset("planning-research-v1")
    scenarios = dataset["scenarios"]

    assert len(scenarios) == 72
    assert len({scenario["id"] for scenario in scenarios}) == 72
    assert dataset_sha256("planning-research-v1") == (
        "7bb1f57235ce7e307d38e9728b54e3f1c246085c7b125e13a40357cca90d519b"
    )
    assert {
        split: sum(scenario["split"] == split for scenario in scenarios)
        for split in ("development", "validation", "held_out_test")
    } == {"development": 24, "validation": 24, "held_out_test": 24}
    assert {scenario["category"] for scenario in scenarios} == {
        "basic_and_multi_city",
        "tight_budget",
        "driving_limit",
        "walking_limit",
        "opening_hours",
        "activity_duration",
        "transport_schedule",
        "preference_and_exclusion_conflict",
        "tool_failure_recovery",
        "dynamic_replanning",
        "insufficient_data",
    }

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        try:
            itinerary = optimize_itinerary(request)
            outcome = itinerary.solver_outcome
            assessments = {item.name: item.status for item in itinerary.constraint_assessments}
        except NoFeasiblePlan as error:
            outcome = error.outcome
            assessments = {}
        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]
        assert set(scenario["unverified_constraints"]).issubset(
            {name for name, status in assessments.items() if status == "UNVERIFIED"}
        ), scenario["id"]

        if scenario["replan_request"]:
            revised = optimize_itinerary(TripRequest.model_validate(scenario["replan_request"]))
            closed_place = scenario["environment_change"]["place"]
            assert closed_place not in {day.city for day in revised.days}, scenario["id"]


def test_fixture_run_records_observable_trajectory_without_raw_messages() -> None:
    dataset = load_dataset("planning-research-v2")
    scenario = next(
        item
        for item in dataset["scenarios"]
        if item["split"] == "VALIDATION" and item["research_status"] == "SCORABLE_OFFLINE"
    )
    result = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))

    assert result["trajectory_events"]
    assert all("messages" not in event and "reasoning" not in event for event in result["trajectory_events"])


def test_planning_research_v2_has_disjoint_splits_and_correct_solver_labels() -> None:
    dataset = load_dataset("planning-research-v2")
    scenarios = dataset["scenarios"]
    splits = ("TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST")

    assert len(scenarios) == 136
    assert len({scenario["id"] for scenario in scenarios}) == len(scenarios)
    assert len({scenario["request"]["goal"] for scenario in scenarios}) == len(scenarios)
    assert len({scenario["leakage_group"] for scenario in scenarios}) == len(scenarios)
    assert dataset_sha256("planning-research-v2") == (
        "af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d"
    )
    assert {
        split: sum(scenario["split"] == split for scenario in scenarios)
        for split in splits
    } == {split: 34 for split in splits}
    assert all(
        {scenario["split"] for scenario in scenarios if scenario["category"] == category} == set(splits)
        for category in {scenario["category"] for scenario in scenarios}
    )
    assert dataset["methodology"]["source_datasets_preserved"] == [
        "nz-reference-v1",
        "planning-research-v1",
    ]
    groups_by_split = {
        split: {scenario["leakage_group"] for scenario in scenarios if scenario["split"] == split}
        for split in splits
    }
    for index, left in enumerate(splits):
        for right in splits[index + 1 :]:
            assert groups_by_split[left].isdisjoint(groups_by_split[right])

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        try:
            outcome = optimize_itinerary(request).solver_outcome
        except NoFeasiblePlan as error:
            outcome = error.outcome
        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]


def test_v2_all_evaluations_seal_the_held_out_test_split() -> None:
    dataset = load_dataset("planning-research-v2")

    selected = select_evaluation_scenarios(dataset, "ALL")

    assert len(selected) == 102
    assert {scenario["split"] for scenario in selected} == {
        "TRAIN",
        "DEVELOPMENT",
        "VALIDATION",
    }
    with pytest.raises(ValueError, match="HELD_OUT_TEST is sealed"):
        select_evaluation_scenarios(dataset, "HELD_OUT_TEST")


def test_live_model_evaluation_is_rejected_without_spending() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/evaluations",
            json={
                "dataset_version": "planning-research-v2",
                "strategy": "LANGGRAPH_FIXTURE_AGENT",
                "configuration": {"model_mode": "LIVE_MODEL"},
            },
        )

    assert response.status_code == 409
    assert "PENDING_AUTHORIZATION" in response.json()["detail"]


def test_held_out_evaluation_is_rejected_until_candidate_freeze() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/evaluations",
            json={
                "dataset_version": "planning-research-v2",
                "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                "configuration": {"selected_split": "HELD_OUT_TEST"},
            },
        )

    assert response.status_code == 409
    assert "HELD_OUT_TEST is sealed" in response.json()["detail"]


def test_dspy_plan_is_zero_call_and_excludes_validation_and_test_examples() -> None:
    plan = build_dspy_optimization_plan()
    dataset = load_dataset("planning-research-v2")
    scenario_ids = {
        split: {
            scenario["id"]
            for scenario in dataset["scenarios"]
            if scenario["split"] == split
        }
        for split in ("TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST")
    }

    assert plan["status"] == "PENDING_AUTHORIZATION"
    assert plan["execution_status"] == "NOT_EXECUTED"
    assert plan["live_model_calls"] == 0
    assert plan["estimated_cost_usd"] == "0"
    assert set(plan["train_scenario_ids"]) == scenario_ids["TRAIN"]
    assert set(plan["development_scenario_ids"]) == scenario_ids["DEVELOPMENT"]
    assert not (set(plan["train_scenario_ids"]) & scenario_ids["HELD_OUT_TEST"])
    assert plan["validation_scenario_ids_in_plan"] is False
    assert plan["held_out_scenario_ids_in_plan"] is False


def test_dspy_plan_rejects_cross_split_leakage_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.evaluation import dspy_optimization

    dataset = load_dataset("planning-research-v2")
    rows = [dict(scenario) for scenario in dataset["scenarios"]]
    train = next(row for row in rows if row["split"] == "TRAIN")
    development = next(row for row in rows if row["split"] == "DEVELOPMENT")
    train["leakage_group"] = development["leakage_group"]
    monkeypatch.setattr(dspy_optimization, "load_dataset", lambda _version: dataset | {"scenarios": rows})

    with pytest.raises(ValueError, match="leakage groups must be disjoint"):
        dspy_optimization.build_dspy_optimization_plan()


def test_dspy_example_builder_filters_unscorable_scenarios_and_protects_test_split() -> None:
    pytest.importorskip("dspy")
    from app.evaluation.dspy_optimization import build_dspy_examples

    train_examples = build_dspy_examples("planning-research-v2", "TRAIN")
    validation_examples = build_dspy_examples(
        "planning-research-v2", "VALIDATION", candidate_frozen=True
    )

    assert len(train_examples) == 26
    assert len(validation_examples) == 26
    with pytest.raises(ValueError, match="only after the candidate prompt is frozen"):
        build_dspy_examples("planning-research-v2", "VALIDATION")
    with pytest.raises(ValueError, match="cannot read HELD_OUT_TEST"):
        build_dspy_examples("planning-research-v2", "HELD_OUT_TEST", candidate_frozen=True)


def test_dspy_targets_include_only_constraints_explicit_in_the_goal_text() -> None:
    from app.evaluation.dspy_optimization import explicit_constraint_targets

    dataset = load_dataset("planning-research-v2")
    by_id = {scenario["id"]: scenario for scenario in dataset["scenarios"]}

    balanced = explicit_constraint_targets(by_id["lab-train-01-01"])
    assert balanced == {
        "start_date": "2027-01-05",
        "end_date": "2027-01-06",
        "origin": "Auckland",
        "destination": "Rotorua",
        "budget_total_minor": 360000,
        "transportation": "driving",
    }
    assert "travellers" not in balanced
    assert "max_daily_driving_minutes" not in balanced

    zero_budget = explicit_constraint_targets(by_id["lab-train-02-02"])
    assert zero_budget["budget_total_minor"] == 0
    assert "travellers" not in zero_budget

    conflict = explicit_constraint_targets(by_id["lab-train-05-01"])
    assert conflict["must_visit"] == ["Queenstown"]
    assert conflict["excluded_places"] == ["Queenstown"]
    assert "origin" not in conflict
    assert "destination" not in conflict

    missing_dates = explicit_constraint_targets(by_id["lab-train-09-01"])
    assert missing_dates == {"destination": "Taupō", "travellers": 3}

    walking = explicit_constraint_targets(by_id["lab-train-10-01"])
    assert walking["max_walking_distance_km"] == 0.5


def test_dspy_gepa_uses_the_guarded_reflection_lm_and_current_metric_contract() -> None:
    dspy = pytest.importorskip("dspy")
    from types import SimpleNamespace

    from app.evaluation.dspy_optimization import (
        EXTRACTION_FIELDS,
        build_dspy_gepa_optimizer,
        dspy_constraint_extraction_metric,
    )

    reflection_lm = dspy.LM(
        model="openai/offline-contract-test",
        api_key="offline-test-key",
        api_base="http://127.0.0.1:1",
        cache=False,
        num_retries=0,
    )
    optimizer = build_dspy_gepa_optimizer(max_metric_calls=8, reflection_lm=reflection_lm)

    assert optimizer.max_metric_calls == 8
    assert optimizer.reflection_lm is reflection_lm
    expected = {field: None for field in EXTRACTION_FIELDS}
    expected["destination"] = "Rotorua"
    example = SimpleNamespace(expected_constraints_json=json.dumps(expected))
    prediction = SimpleNamespace(constraints_json=json.dumps(expected))
    assert dspy_constraint_extraction_metric(example, prediction, None, "predict", {}) == 1.0
    with pytest.raises(ValueError, match="budget-guarded reflection"):
        build_dspy_gepa_optimizer(max_metric_calls=8, reflection_lm=None)


def test_dspy_execution_requires_an_exact_zero_call_readiness_manifest() -> None:
    from scripts.run_dspy_optimization import _verify_prepared_artifact

    keys = (
        "dataset_sha256",
        "target_label_protocol",
        "source_git_sha",
        "provider",
        "model_identifier",
        "pricing_version",
        "input_price_usd_per_million_tokens",
        "output_price_usd_per_million_tokens",
        "max_output_tokens",
        "development_pilot_scenario_ids",
        "campaign_ledger_run_id",
        "model_call_limit",
        "optimizer_model_call_limit",
        "optimizer_metric_call_limit",
        "validation_model_call_reserve",
        "registered_run_budget_cap_usd",
        "registered_batch_cap_usd",
        "campaign_authorized_cap_usd",
        "campaign_used_before_run_usd",
        "budget_batch_id",
    )
    prepared = {key: f"value-{key}" for key in keys}
    prepared.update(status="READY_TO_RUN", model_calls_made=0)
    _verify_prepared_artifact(prepared, prepared.copy())

    stale = prepared.copy()
    stale["source_git_sha"] = "old-source"
    with pytest.raises(RuntimeError, match="does not match current source"):
        _verify_prepared_artifact(stale, prepared)

    with pytest.raises(RuntimeError, match="zero-call READY_TO_RUN"):
        _verify_prepared_artifact(prepared | {"model_calls_made": 1}, prepared)


def test_deepseek_balance_preflight_uses_a_conservative_currency_gate_without_persisting_amounts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal
    from types import SimpleNamespace

    from app.config.settings import Settings
    from scripts.run_dspy_optimization import _read_deepseek_balance

    request_calls: list[dict[str, object]] = []

    def fake_get(url, *, headers, timeout):
        request_calls.append({"url": url, "headers": headers, "timeout": timeout})
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "is_available": True,
                "balance_infos": [
                    {
                        "currency": "CNY",
                        "total_balance": "100.00",
                        "granted_balance": "100.00",
                        "topped_up_balance": "0.00",
                    }
                ],
            },
        )

    monkeypatch.setattr("scripts.run_dspy_optimization.httpx.get", fake_get)
    result = _read_deepseek_balance(
        Settings(_env_file=None, deepseek_api_key="synthetic-test-key"), Decimal("0.20")
    )

    assert result["cushion_satisfied"] is True
    assert result["balance_amount_persisted"] is False
    assert "balance_infos" not in result
    assert request_calls[0]["url"] == "https://api.deepseek.com/user/balance"
    assert request_calls[0]["timeout"] == 10.0

    def insufficient_get(_url, *, headers, timeout):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "is_available": True,
                "balance_infos": [{"currency": "CNY", "total_balance": "1.00"}],
            },
        )

    monkeypatch.setattr("scripts.run_dspy_optimization.httpx.get", insufficient_get)
    with pytest.raises(RuntimeError, match="ACCOUNT_BALANCE_INSUFFICIENT"):
        _read_deepseek_balance(
            Settings(_env_file=None, deepseek_api_key="synthetic-test-key"), Decimal("0.20")
        )


def test_deepseek_model_catalog_preflight_checks_only_the_configured_model_and_output_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.config.settings import Settings
    from scripts.run_dspy_optimization import _read_deepseek_model_catalog

    monkeypatch.setattr(
        "scripts.run_dspy_optimization.httpx.get",
        lambda *_args, **_kwargs: SimpleNamespace(
            status_code=200,
            json=lambda: {
                "object": "list",
                "data": [
                    {
                        "id": "deepseek-flash",
                        "context_window": 1_048_576,
                        "max_output_tokens": 393_216,
                    }
                ],
            },
        ),
    )
    result = _read_deepseek_model_catalog(
        Settings(
            _env_file=None,
            model_provider="DEEPSEEK_API",
            model_name="deepseek-flash",
            deepseek_api_key="synthetic-test-key",
            max_output_tokens=256,
        )
    )
    assert result["model_available"] is True
    assert result["configured_max_output_tokens"] == 256
    assert result["context_window"] == 1_048_576

    with pytest.raises(RuntimeError, match="MODEL_CATALOG_MODEL_NOT_FOUND"):
        _read_deepseek_model_catalog(
            Settings(
                _env_file=None,
                model_provider="DEEPSEEK_API",
                model_name="retired-model",
                deepseek_api_key="synthetic-test-key",
            )
        )


def test_dspy_budget_guard_rejects_before_the_provider_call(monkeypatch) -> None:
    pytest.importorskip("dspy")
    from app.agent import budget as budget_module
    from app.config.settings import Settings
    from app.evaluation.dspy_optimization import build_budget_guarded_dspy_lm

    reservation_attempts: list[dict[str, object]] = []

    def reject_before_provider(**kwargs):
        reservation_attempts.append(kwargs)
        raise budget_module.ModelBudgetError("synthetic campaign ledger cap")

    monkeypatch.setattr("app.evaluation.dspy_optimization.reserve_model_call", reject_before_provider)
    settings = Settings(
        model_provider="DEEPSEEK_API",
        model_name="deepseek-chat",
        deepseek_api_key="synthetic-not-a-real-key",
        max_cost_usd="0.05",
        max_batch_cost_usd="0.10",
        model_input_usd_per_million_tokens="0.20",
        model_output_usd_per_million_tokens="0.60",
        model_pricing_version="synthetic-deepseek-card-v1",
    )

    lm = build_budget_guarded_dspy_lm(
        run_id=str(uuid4()),
        settings=settings,
        max_model_calls=1,
    )

    assert lm.model == "openai/deepseek-chat"
    assert "thinking" not in lm.kwargs
    assert lm.kwargs["reasoning_effort"] == "none"
    with pytest.raises(RuntimeError, match="synthetic campaign ledger cap"):
        lm("synthetic prompt that cannot fit in the configured budget")

    assert lm.budget_snapshot()["model_call_count"] == 0
    assert lm.budget_snapshot()["budget_exhaustion_count"] == 1
    assert len(reservation_attempts) == 1


def test_dspy_deepseek_reasoning_parameters_build_offline_without_provider_call() -> None:
    pytest.importorskip("dspy")
    from dspy.clients.requests import build_request

    from app.config.settings import Settings
    from app.evaluation.dspy_optimization import build_budget_guarded_dspy_lm

    settings = Settings(
        model_provider="DEEPSEEK_API",
        model_name="deepseek-flash",
        deepseek_api_key="offline-test-only",
        max_cost_usd="0.05",
        max_batch_cost_usd="0.10",
        model_input_usd_per_million_tokens="0.30",
        model_output_usd_per_million_tokens="1.20",
        model_pricing_version="offline-test-price-card-v1",
        max_output_tokens=120,
    )
    lm = build_budget_guarded_dspy_lm(
        run_id=str(uuid4()),
        settings=settings,
        max_model_calls=1,
    )

    request = build_request(lm, "offline reasoning dialect contract probe")

    assert request.config.reasoning is not None
    assert request.config.reasoning.is_off
    assert request.config.max_tokens == 120
    assert lm.budget_snapshot()["model_call_count"] == 0


def test_dspy_budget_guard_settles_mocked_usage_and_provider_ids(monkeypatch) -> None:
    dspy = pytest.importorskip("dspy")
    from uuid import uuid4

    from app.config.settings import Settings
    from app.evaluation import dspy_optimization

    attempt_id = uuid4()
    reservations: list[dict[str, object]] = []
    evidence_records: list[dict[str, object]] = []
    settlements: list[dict[str, object]] = []

    monkeypatch.setattr(
        dspy_optimization,
        "reserve_model_call",
        lambda **kwargs: reservations.append(kwargs) or attempt_id,
    )
    monkeypatch.setattr(
        dspy_optimization,
        "record_model_response_evidence",
        lambda _attempt_id, evidence, **kwargs: (
            evidence_records.append({"evidence": evidence, **kwargs}) or evidence,
            "evidence-sha256",
        ),
    )
    monkeypatch.setattr(
        dspy_optimization,
        "settle_model_call",
        lambda _attempt_id, usage, **kwargs: settlements.append({"usage": usage, **kwargs}),
    )
    monkeypatch.setattr(
        dspy_optimization,
        "mark_model_call_unknown",
        lambda *_args, **_kwargs: pytest.fail("Known mocked usage must not be marked unknown."),
    )

    def offline_lm_call(self, prompt=None, *, cache=None, rollout_id=None, **options):
        del prompt, cache, rollout_id, options
        self.history.append(
            {
                "usage": {"prompt_tokens": 21, "completion_tokens": 5},
                "request": {"_request_id": "mock-request-123"},
                "response": {"id": "mock-response-456"},
            }
        )
        return ["mocked response"]

    monkeypatch.setattr(dspy.LM, "__call__", offline_lm_call)
    settings = Settings(
        model_provider="DEEPSEEK_API",
        model_name="deepseek-flash",
        deepseek_api_key="offline-test-only",
        max_cost_usd="0.05",
        max_batch_cost_usd="0.05",
        model_input_usd_per_million_tokens="0.30",
        model_output_usd_per_million_tokens="1.20",
        model_pricing_version="offline-test-price-card-v1",
        max_output_tokens=120,
    )
    lm = dspy_optimization.build_budget_guarded_dspy_lm(
        run_id="00000000-0000-0000-0000-000000000123",
        settings=settings,
        max_model_calls=1,
    )

    assert lm("offline contract only") == ["mocked response"]
    assert len(reservations) == 1
    assert reservations[0]["call_kind"] == "dspy_optimization"
    assert len(evidence_records) == 1
    assert evidence_records[0]["provider_request_id"] == "mock-request-123"
    assert evidence_records[0]["provider_response_id"] == "mock-response-456"
    assert settlements == [
        {
            "usage": (21, 5),
            "response_evidence_sha256": "evidence-sha256",
            "provider_request_id": "mock-request-123",
            "provider_response_id": "mock-response-456",
        }
    ]
    with pytest.raises(RuntimeError, match="budget exhausted before provider request"):
        lm("the second provider request must be rejected")

    assert lm.budget_snapshot()["model_call_count"] == 1
    assert lm.budget_snapshot()["budget_exhaustion_count"] == 1


def test_fixture_dataset_records_recovery_and_non_recovery() -> None:
    dataset = load_dataset("planning-research-v1")
    scenarios = [item for item in dataset["scenarios"] if item["category"] == "tool_failure_recovery"]

    for scenario in scenarios:
        request = TripRequest.model_validate(scenario["request"])
        result = _run_fixture_evaluation_scenario(scenario, request)
        tool_name = scenario["failure_injection"]["tool_name"]
        attempts = [item["status"] for item in result["observations"] if item["name"] == tool_name]
        recovered = "failed" in attempts and "succeeded" in attempts

        assert result["solver_outcome"] in scenario["expected_solver_outcomes"]
        assert result["status"] == "completed"
        assert recovered is scenario["expected_tool_recovered"]


def test_fixture_strategy_matches_planning_research_outcomes_and_uncertainty() -> None:
    dataset = load_dataset("planning-research-v1")
    for scenario in dataset["scenarios"]:
        request = TripRequest.model_validate(scenario["request"])
        result = _run_fixture_evaluation_scenario(scenario, request)
        outcome = result.get("solver_outcome")
        if result.get("status") == "awaiting_clarification":
            outcome = "INSUFFICIENT_DATA"
        assessments = {
            item["name"]: item["status"]
            for item in result.get("itinerary", {}).get("constraint_assessments", [])
        }

        assert outcome in scenario["expected_solver_outcomes"], scenario["id"]
        assert all(assessments.get(name) == "UNVERIFIED" for name in scenario["unverified_constraints"]), scenario["id"]

        if scenario.get("replan_request"):
            revised_scenario = {**scenario, "failure_injection": {}}
            revised = _run_fixture_evaluation_scenario(
                revised_scenario,
                TripRequest.model_validate(scenario["replan_request"]),
            )
            closed_place = scenario["environment_change"]["place"]
            assert revised.get("solver_outcome") in scenario.get(
                "expected_replan_outcomes", scenario["expected_solver_outcomes"]
            ), scenario["id"]
            assert closed_place not in {
                day["city"] for day in revised.get("itinerary", {}).get("days", [])
            }, scenario["id"]


def test_fixture_dynamic_replanning_avoids_a_user_reported_closure() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(item for item in dataset["scenarios"] if item["category"] == "dynamic_replanning")
    initial = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))
    revised = _run_fixture_evaluation_scenario(
        {**scenario, "failure_injection": {}},
        TripRequest.model_validate(scenario["replan_request"]),
    )
    closed_place = scenario["environment_change"]["place"]

    assert initial["status"] == "completed"
    assert revised["status"] == "completed"
    assert closed_place not in {day["city"] for day in revised["itinerary"]["days"]}


def test_fixture_distinguishes_missing_data_from_infeasibility() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(
        item for item in dataset["scenarios"] if item["id"].endswith("insufficient-unknown_origin")
    )
    result = _run_fixture_evaluation_scenario(scenario, TripRequest.model_validate(scenario["request"]))

    assert result["status"] == "failed"
    assert result["solver_outcome"] == "INSUFFICIENT_DATA"


def test_reproducibility_runner_labels_missing_dates_as_insufficient_data() -> None:
    dataset = load_dataset("planning-research-v1")
    scenario = next(item for item in dataset["scenarios"] if item["id"].endswith("missing_dates"))
    result = execute_scenario(
        scenario,
        "LANGGRAPH_FIXTURE_AGENT",
    )

    assert result["solver_outcome"] == "INSUFFICIENT_DATA"


def test_infeasibility_diagnostics_are_not_candidate_constraint_violations() -> None:
    diagnostic_only = {"cities": [], "checks": [{"name": "route_feasibility", "passed": False}]}
    invalid_candidate = {"cities": ["Rotorua"], "checks": [{"name": "budget_compliance", "passed": False}]}

    assert has_hard_constraint_violation(diagnostic_only) is False
    assert has_hard_constraint_violation(invalid_candidate) is True


def test_route_and_budget_diagnostics_are_not_candidate_feasibility_scores() -> None:
    diagnostic_only = {"cities": []}
    check_map = {"route_feasibility": False, "budget_compliance": False}

    assert candidate_constraint_check(diagnostic_only, check_map, "route_feasibility") is None
    assert candidate_constraint_check(diagnostic_only, check_map, "budget_compliance") is None


def test_solver_reports_only_a_solver_proven_status() -> None:
    request = TripRequest(
        goal="Plan a two-day Auckland to Rotorua trip.",
        origin="Auckland",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
        budget_total_minor=300_000,
    )

    result = optimize_itinerary(request)

    assert result.solver_outcome in {"OPTIMAL", "FEASIBLE"}
    assert any(item.name == "route_data_quality" and item.status == "UNVERIFIED" for item in result.constraint_assessments)


def test_unsupported_hard_requirements_remain_unverified() -> None:
    request = TripRequest(
        goal="Plan a Rotorua visit with a short walk.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
        budget_total_minor=150_000,
        max_walking_distance_km=3,
        additional_requirements="Only visit venues open after 10:00 and spend 2 hours at the activity.",
    )

    itinerary = optimize_itinerary(request)
    assessments = {item.name: item for item in itinerary.constraint_assessments}

    assert assessments["maximum_walking_distance"].status == "UNVERIFIED"
    assert assessments["free_text_requirements"].status == "UNVERIFIED"
    assert assessments["free_text_requirements"].hard is None
    assert assessments["opening_hours"].status == "UNVERIFIED"
    assert assessments["activity_duration"].status == "UNVERIFIED"
    assert assessments["estimated_price_data"].status == "UNVERIFIED"


def test_transport_availability_requirement_is_preserved_for_driving_cases() -> None:
    dataset = load_dataset("planning-research-v2")
    cases = [
        scenario
        for scenario in dataset["scenarios"]
        if scenario["id"] in {"lab-validation-13-01", "lab-validation-13-02"}
    ]

    assert len(cases) == 2
    for scenario in cases:
        request = TripRequest.model_validate(scenario["request"])
        itinerary = optimize_itinerary(request)
        assessments = {item.name: item for item in itinerary.constraint_assessments}

        assert request.transportation == "driving"
        assert transport_availability_requested(request)
        assert assessments["transport_availability"].status == "UNVERIFIED"
        assert assessments["free_text_requirements"].status == "UNVERIFIED"
        assert all(day.route_availability_status == "UNVERIFIED" for day in itinerary.days)
        assert itinerary.solver_status == "SOLVER_OPTIMAL"
        assert itinerary.model_feasibility_status == "MODEL_FEASIBLE"
        assert itinerary.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED"


def test_feasibility_statuses_keep_solver_model_and_world_evidence_separate() -> None:
    request = TripRequest(
        goal="Plan a short Rotorua visit.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
    )
    itinerary = optimize_itinerary(request)

    assert itinerary.solver_status == "SOLVER_OPTIMAL"
    assert itinerary.solver_outcome == "OPTIMAL"
    assert itinerary.model_feasibility_status == "MODEL_FEASIBLE"
    assert itinerary.real_world_feasibility_status == "REAL_WORLD_FEASIBILITY_UNVERIFIED"
    assert derive_feasibility_statuses("INSUFFICIENT_DATA", [], []) == (
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
    )


def test_driving_request_without_availability_requirement_does_not_invent_one() -> None:
    request = TripRequest(
        goal="Plan a two-day Rotorua visit.",
        destination="Rotorua",
        start_date="2027-01-10",
        end_date="2027-01-11",
    )

    assert not transport_availability_requested(request)
    itinerary = optimize_itinerary(request)
    assessments = {item.name: item for item in itinerary.constraint_assessments}
    assert assessments["transport_availability"].status == "NOT_APPLICABLE"


def test_missing_trip_dates_are_not_reported_as_infeasible() -> None:
    request = TripRequest(goal="Plan a short trip to Rotorua.", destination="Rotorua")

    with pytest.raises(NoFeasiblePlan) as error:
        optimize_itinerary(request)

    assert error.value.outcome == "INSUFFICIENT_DATA"


def test_strategy_inventory_reports_runtime_and_validation_scope() -> None:
    catalog = strategy_catalog(Settings(model_provider="FIXTURE_MODEL"))
    by_id = {item["id"]: item for item in catalog}

    assert set(by_id) == {
        "DETERMINISTIC_SOLVER",
        "LLM_DIRECT",
        "LLM_TOOL_CALLING_NO_SOLVER",
        "LLM_TOOL_CALLING",
        "REACT",
        "PLAN_AND_EXECUTE",
        "REFLECTION",
        "HYBRID_LLM_OR_TOOLS",
        "SINGLE_AGENT_LANGGRAPH",
        "MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        "MULTI_AGENT_SUPERVISOR_WORKERS",
        "MULTI_AGENT_PARALLEL_RESEARCH",
    }
    assert {
        item["id"] for item in catalog if item["product_selectable"]
    } == set(PlanningStrategy.__args__)
    assert by_id["DETERMINISTIC_SOLVER"]["readiness"] == "READY_OFFLINE"
    assert by_id["LLM_DIRECT"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["LLM_TOOL_CALLING_NO_SOLVER"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["HYBRID_LLM_OR_TOOLS"]["readiness"] == "READY_WITH_FIXTURE"
    assert by_id["PLAN_AND_EXECUTE"]["implementation"] == "IMPLEMENTED"
    assert by_id["PLAN_AND_EXECUTE"]["readiness"] == "READY_WITH_FIXTURE"
    assert "not an independent comparison arm" in by_id["LLM_TOOL_CALLING"]["execution_note"]
    assert "bounded incremental action-observation turns" in by_id["REACT"]["execution_note"]
    assert by_id["REFLECTION"]["uses_solver"] is True
    assert by_id["REFLECTION"]["runtime_entrypoint"].startswith("agent.runtime.replan")
    assert by_id["SINGLE_AGENT_LANGGRAPH"]["reflection_support"] is True
    assert by_id["SINGLE_AGENT_LANGGRAPH"]["memory_support"] is False
    assert by_id["MULTI_AGENT_SUPERVISOR_WORKERS"]["multi_agent_support"] is True
    assert by_id["MULTI_AGENT_SUPERVISOR_WORKERS"]["uses_solver"] is True
    assert by_id["LLM_DIRECT"]["product_selectable"] is False
    assert by_id["LLM_DIRECT"]["uses_solver"] is False
    assert by_id["DETERMINISTIC_SOLVER"]["live_model_validation"] == "NOT_APPLICABLE_NO_MODEL"
    assert by_id["MULTI_AGENT_PARALLEL_RESEARCH"]["live_model_validation"].startswith("LIMITED_LIVE_GATE_E")


def test_strategy_catalog_is_exposed_without_a_database_dependency() -> None:
    with TestClient(app) as client:
        response = client.get("/api/strategies")

    assert response.status_code == 200
    catalog = {item["id"]: item for item in response.json()}
    assert catalog["DETERMINISTIC_SOLVER"]["readiness"] == "READY_OFFLINE"
    assert catalog["LLM_DIRECT"]["readiness"] == "READY_WITH_FIXTURE"
    assert catalog["LLM_TOOL_CALLING_NO_SOLVER"]["readiness"] == "READY_WITH_FIXTURE"
    assert catalog["SINGLE_AGENT_LANGGRAPH"]["product_selectable"] is True
    assert catalog["MULTI_AGENT_SUPERVISOR_WORKERS"]["uses_solver"] is True


def test_planning_research_dataset_can_be_started_through_the_api(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSession:
        evaluation = None

        def add(self, evaluation: object) -> None:
            self.evaluation = evaluation
            evaluation.id = uuid4()  # type: ignore[attr-defined]
            evaluation.started_at = datetime.now(timezone.utc)  # type: ignore[attr-defined]

        def commit(self) -> None:
            pass

        def refresh(self, evaluation: object) -> None:
            assert evaluation is self.evaluation

        def execute(self, _statement):
            return None

        def scalar(self, _statement):
            return None

    fake_session = FakeSession()

    def override_get_db():
        yield fake_session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.execution.worker.ExecutionWorker.start", lambda _worker: None)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/evaluations",
                json={
                    "dataset_version": "planning-research-v1",
                    "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 202
    assert response.json()["dataset_version"] == "planning-research-v1"
