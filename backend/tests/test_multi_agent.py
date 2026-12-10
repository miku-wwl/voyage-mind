from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timezone

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from app.agent.multi_agent import (
    AGENT_CONTRACTS,
    MULTI_AGENT_PATTERNS,
    PARALLEL_RESEARCH_WORKERS,
    SEQUENTIAL_SPECIALISTS,
    SUPERVISOR_ACTION_SYSTEM_PROMPT,
    SUPERVISOR_WORKERS,
    SharedBatchLedger,
    SharedExecutionBudget,
    SupervisorNextAction,
    SupervisorWorkerPlan,
    TripItinerary,
    WorkerOutput,
    _budget_optimizer_node,
    _invoke_tool,
    _run_research_worker,
    _tracked_node,
    _validated_worker_output,
    run_multi_agent_pattern,
)
from app.api.schemas import EvaluationCreate
from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256
from app.evaluation.multi_agent import _rate, evaluate_multi_agent_dataset
from app.execution.boundaries import report_operations
from app.tools.registry import TOOL_REGISTRY


def _request() -> TripRequest:
    return TripRequest(
        goal="Plan two days from Auckland to Rotorua under NZD 3,000.",
        origin="Auckland",
        destination="Rotorua",
        start_date=date(2027, 1, 10),
        end_date=date(2027, 1, 11),
        budget_total_minor=300_000,
    )


def test_multi_agent_aggregate_excludes_unscorable_scenarios() -> None:
    rows = [
        {"metrics": {"scorable_offline": True, "task_success": True}},
        {"metrics": {"scorable_offline": False, "task_success": False}},
    ]

    assert _rate(rows, "task_success") == 1.0


def test_multi_agent_tool_watchdog_receives_events_from_executor_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    caller = threading.get_ident()
    reports = []
    tool = SimpleNamespace(invoke=lambda _arguments: {"different_thread": threading.get_ident() != caller})
    monkeypatch.setitem(TOOL_REGISTRY, "get_route_options", tool)
    budget = SharedExecutionBudget(max_tool_calls=1, max_agent_calls=2, max_supervisor_turns=1, worker_timeout_ms=2000)
    with report_operations(reports.append):
        record = _invoke_tool("transportation", "get_route_options", {}, budget, 1)
    assert record["result"] == {"different_thread": True}
    assert [report[0] for report in reports] == ["begin", "end"]
    assert all(report[2] == "tool" for report in reports)


def test_agent_contracts_define_scopes_tools_budgets_and_completion() -> None:
    from app.agent.multi_agent import _live_tool_arguments_match_scope

    for role, contract in AGENT_CONTRACTS.items():
        assert contract.role == role
        assert contract.input_schema
        assert contract.output_schema
        assert contract.execution_budget
        assert contract.failure_policy
        assert contract.completion_condition
    assert set(AGENT_CONTRACTS["transportation"].allowed_tools) == {
        "get_route_options",
        "search_flights",
    }
    assert AGENT_CONTRACTS["transportation"].context_scope == (
        "origin",
        "destination",
        "transportation",
    )
    assert _live_tool_arguments_match_scope(
        "transportation",
        "get_route_options",
        {"origin": "Auckland", "destination": "Rotorua", "transportation": "driving"},
        {"origin": "Auckland", "destination": "Rotorua", "transportation": "driving"},
    )
    assert not _live_tool_arguments_match_scope(
        "transportation",
        "get_route_options",
        {"origin": "Auckland", "destination": "Wellington", "transportation": "driving"},
        {"origin": "Auckland", "destination": "Rotorua", "transportation": "driving"},
    )
    assert not _live_tool_arguments_match_scope(
        "transportation",
        "search_flights",
        {"origin": "Auckland", "destination": "Rotorua"},
        {"origin": "Auckland", "destination": "Rotorua", "transportation": "driving"},
    )
    assert _live_tool_arguments_match_scope(
        "accommodation",
        "search_accommodation",
        {"destination": "Rotorua", "nights": 1, "travellers": 2},
        {"destination": "Rotorua", "nights": 1, "travellers": 2},
    )


def test_parallel_contexts_are_isolated_by_specialist() -> None:
    from app.agent.multi_agent import _context_for_role

    request = _request()
    assert set(_context_for_role("destination_research", request)) == {
        "goal",
        "destination",
        "must_visit",
    }
    assert set(_context_for_role("transportation", request)) == {
        "origin",
        "destination",
        "transportation",
    }
    assert set(_context_for_role("accommodation", request)) == {
        "destination",
        "nights",
        "travellers",
    }


def test_multi_agent_optimizer_consumes_fresh_route_matrix_observations() -> None:
    from app.tools.simulated_environment import CITY_POINTS

    request = TripRequest(
        goal="Plan a one-day drive from Queenstown to Milford Sound under one hour.",
        origin="Queenstown",
        destination="Milford Sound",
        start_date="2027-03-01",
        end_date="2027-03-01",
        max_daily_driving_minutes=60,
        budget_total_minor=500_000,
        planning_strategy=SEQUENTIAL_SPECIALISTS,
    )
    city_ids = list(CITY_POINTS)
    count = len(city_ids)
    durations = [[0 if i == j else 10_800 for j in range(count)] for i in range(count)]
    distances = [[0 if i == j else 230_000 for j in range(count)] for i in range(count)]
    queenstown_index = city_ids.index("queenstown")
    milford_index = city_ids.index("milford-sound")
    durations[queenstown_index][milford_index] = 1_800
    distances[queenstown_index][milford_index] = 25_000
    planning_observations = [
        {
            "purpose": "route",
            "solver_effect": "SOLVER_INPUT",
            "observation": {
                "provider": "osrm_demo",
                "capability": "driving_route_matrix",
                "availability": "AVAILABLE",
                "freshness": "FRESH",
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "cache_ttl_seconds": 3_600,
                "source_uri": "https://router.project-osrm.org/table/v1/driving",
                "source_title": "OSRM driving route matrix",
                "license": "OpenStreetMap data under ODbL; OSRM software under BSD-2-Clause",
                "data": {
                    "city_ids": city_ids,
                    "durations_seconds": durations,
                    "distances_m": distances,
                },
            },
        }
    ]

    result = run_multi_agent_pattern(
        SEQUENTIAL_SPECIALISTS,
        request,
        planning_observations=planning_observations,
    )

    assert result["status"] == "completed"
    assert result["itinerary"]["days"][0]["driving_minutes"] == 30
    assert result["itinerary"]["days"][0]["route_data_mode"] == "LIVE_READ_ONLY_DATA"


@pytest.mark.parametrize("pattern", MULTI_AGENT_PATTERNS)
def test_patterns_include_confirmed_must_visit_cities(pattern: str) -> None:
    from app.evaluation.datasets import load_dataset

    scenario = next(
        item for item in load_dataset("planning-research-v1")["scenarios"]
        if item["id"] == "dev-dynamic-replan-01"
    )
    request = TripRequest.model_validate(scenario["request"])
    result = run_multi_agent_pattern(pattern, request, scenario)

    assert result["status"] == "completed"
    assert result["solver_outcome"] in {"OPTIMAL", "FEASIBLE"}
    assert "Rotorua" in result["cities"]


@pytest.mark.parametrize("pattern", MULTI_AGENT_PATTERNS)
def test_each_pattern_assembles_and_independently_validates_candidate(pattern: str) -> None:
    result = run_multi_agent_pattern(pattern, _request())

    assert result["status"] == "completed"
    assert result["solver_outcome"] in {"OPTIMAL", "FEASIBLE"}
    assert result["cities"]
    assert result["validation_results"]
    assert all(item["passed"] for item in result["validation_results"])
    assert result["model_call_count"] == 0
    assert result["tool_call_count"] <= 8
    assert result["agent_call_count"] <= 24


def test_supervisor_skips_unneeded_workers_and_uses_one_shared_tool_budget() -> None:
    request = _request().model_copy(update={"origin": None})
    result = run_multi_agent_pattern(
        SUPERVISOR_WORKERS,
        request,
        max_tool_calls=2,
        max_agent_calls=24,
    )

    assert result["status"] == "completed"
    assert result["tool_call_count"] == 2
    assert result["specialist_call_count"] == 2
    assert result["tool_call_count"] <= 2
    assert "transportation" not in {item["role"] for item in result["worker_results"]}


def test_supervisor_live_contract_rejects_legacy_role_alias_and_extra_fields() -> None:
    assert "worker_role" in SUPERVISOR_ACTION_SYSTEM_PROMPT
    assert "role'" in SUPERVISOR_ACTION_SYSTEM_PROMPT
    assert SupervisorNextAction.model_validate(
        {"action": "DISPATCH", "worker_role": "destination_research"}
    ).worker_role == "destination_research"

    with pytest.raises(ValidationError):
        SupervisorNextAction.model_validate(
            {"action": "DISPATCH", "role": "destination_research"}
        )
    with pytest.raises(ValidationError):
        SupervisorNextAction.model_validate(
            {"action": "DISPATCH", "worker_role": "destination_research", "type": "json_object"}
        )
    with pytest.raises(ValidationError):
        SupervisorNextAction.model_validate({"action": "DISPATCH"})
    with pytest.raises(ValidationError):
        SupervisorNextAction.model_validate(
            {"action": "FINISH", "worker_role": "destination_research"}
        )
    with pytest.raises(ValidationError):
        SupervisorWorkerPlan.model_validate(
            {"worker_roles": ["destination_research"], "type": "json_object"}
        )
    with pytest.raises(ValidationError):
        SupervisorWorkerPlan.model_validate({"worker_roles": []})
    with pytest.raises(ValidationError):
        SupervisorWorkerPlan.model_validate({"worker_roles": ["unknown_role"]})
    with pytest.raises(ValidationError, match="duplicates"):
        SupervisorWorkerPlan.model_validate(
            {"worker_roles": ["destination_research", "destination_research"]}
        )


def test_unknown_worker_role_fails_closed_before_any_agent_or_tool_call() -> None:
    budget = SharedExecutionBudget(
        max_tool_calls=2, max_agent_calls=4, max_supervisor_turns=2, worker_timeout_ms=100
    )

    with pytest.raises(ValueError, match="Unknown research worker role"):
        _run_research_worker("unknown_role", _request().model_dump(mode="json"), budget)

    assert budget.snapshot()["agent_call_count"] == 0
    assert budget.snapshot()["tool_call_count"] == 0


def test_invalid_worker_output_is_converted_to_a_typed_failure() -> None:
    result = _validated_worker_output(
        "destination_research",
        {"role": "transportation", "status": "failed", "unexpected": "ignored?"},
    )

    validated = WorkerOutput.model_validate(result)
    assert validated.role == "destination_research"
    assert validated.status == "failed"
    assert validated.error == "Worker output failed the registered schema or role check."
    assert validated.model_action == {"output_validation_error_type": "ValidationError"}


def test_solver_resolves_worker_conflict_in_favor_of_explicit_request_constraints() -> None:
    request = TripRequest.model_validate(
        {
            **_request().model_dump(mode="json"),
            "must_visit": ["Rotorua"],
            "excluded_places": ["Taupō"],
        }
    )
    state = {
        "request": request.model_dump(mode="json"),
        "planning_observations": [],
        "solver_configuration": {},
        "worker_results": [
            {"role": "destination_research", "status": "completed", "candidate_cities": ["taupo"]},
            {"role": "transportation", "status": "completed", "candidate_cities": ["taupo"]},
        ],
    }
    budget = SharedExecutionBudget(
        max_tool_calls=1, max_agent_calls=5, max_supervisor_turns=2, worker_timeout_ms=100
    )

    result = _budget_optimizer_node(state, budget)
    itinerary = TripItinerary.model_validate(result["itinerary"])

    assert result["status"] == "assembling"
    assert all(day.city != "Taupō" for day in itinerary.days)
    assert "rotorua" in result["candidate_cities"]


def test_supervisor_failure_does_not_discard_successful_independent_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import multi_agent

    replies = [
        SupervisorWorkerPlan(worker_roles=["destination_research", "transportation"]),
        SupervisorNextAction(action="DISPATCH", worker_role="destination_research"),
        SupervisorNextAction(action="DISPATCH", worker_role="transportation"),
        SupervisorNextAction(action="FINISH"),
    ]

    def fake_invoke_live_structured(_settings, output_schema, _system, _prompt, _run_id, *, call_kind):
        assert call_kind.startswith("multiagent_supervisor_")
        result = replies.pop(0)
        assert isinstance(result, output_schema)
        return result, {"call_kind": call_kind}

    def fake_reserve_model_call(self: SharedExecutionBudget) -> bool:
        self.model_call_count += 1
        return True

    def fake_worker(role: str, _request_data: dict, budget: SharedExecutionBudget) -> dict:
        assert budget.reserve_agent_call(role)
        if role == "destination_research":
            return {"role": role, "status": "failed", "error": "bounded fixture failure"}
        return {
            "role": role,
            "status": "completed",
            "candidate_cities": ["rotorua"],
            "evidence": [],
            "tool_observations": [],
            "attempt_count": 1,
        }

    monkeypatch.setattr(multi_agent, "invoke_live_structured", fake_invoke_live_structured)
    monkeypatch.setattr(SharedExecutionBudget, "reserve_model_call", fake_reserve_model_call)
    monkeypatch.setattr(multi_agent, "_run_research_worker", fake_worker)

    result = run_multi_agent_pattern(
        SUPERVISOR_WORKERS,
        _request(),
        max_tool_calls=3,
        max_agent_calls=18,
        max_supervisor_turns=12,
        max_model_calls=12,
        live_model_settings=Settings(),
        live_run_id="offline-partial-supervisor-probe",
    )

    assert result["status"] == "completed"
    assert [item["status"] for item in result["worker_results"]] == ["failed", "completed"]
    assert result["validation_results"]
    assert all(item["passed"] for item in result["validation_results"])
    assert not replies


def test_supervisor_cannot_dispatch_a_worker_that_is_not_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import multi_agent

    replies = [
        SupervisorWorkerPlan(worker_roles=["destination_research"]),
        SupervisorNextAction(action="DISPATCH", worker_role="transportation"),
    ]

    def fake_invoke_live_structured(_settings, output_schema, _system, _prompt, _run_id, *, call_kind):
        result = replies.pop(0)
        assert isinstance(result, output_schema)
        return result, {"call_kind": call_kind}

    def fake_reserve_model_call(self: SharedExecutionBudget) -> bool:
        self.model_call_count += 1
        return True

    monkeypatch.setattr(multi_agent, "invoke_live_structured", fake_invoke_live_structured)
    monkeypatch.setattr(SharedExecutionBudget, "reserve_model_call", fake_reserve_model_call)

    with pytest.raises(RuntimeError, match="not pending"):
        run_multi_agent_pattern(
            SUPERVISOR_WORKERS,
            _request(),
            max_agent_calls=18,
            max_supervisor_turns=12,
            live_model_settings=Settings(),
            live_run_id="offline-missing-worker-dependency-probe",
        )

    assert not replies


def test_invalid_supervisor_json_is_preserved_as_known_output_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import UUID

    from app.agent import provider

    class FakeStructuredModel:
        def with_structured_output(self, *_args, **_kwargs):
            return self

        def invoke(self, *_args, **_kwargs):
            return {"raw": AIMessage(content="{not-json"), "parsed": None}

    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeStructuredModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: UUID(int=1))
    monkeypatch.setattr(
        provider,
        "record_model_response_evidence",
        lambda _attempt_id, evidence, **_kwargs: (evidence, "a" * 64),
    )
    monkeypatch.setattr(provider, "settle_model_call", lambda *_args, **_kwargs: None)
    settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="DEEPSEEK_API",
        deepseek_api_key="offline-test-key",
    )

    with pytest.raises(provider.StructuredPlanOutputError) as error:
        provider.invoke_live_structured(
            settings,
            SupervisorWorkerPlan,
            "offline test",
            {"request": "synthetic"},
            "offline-invalid-json-run",
            call_kind="multiagent_supervisor_plan",
        )

    assert error.value.error_type == "JSONDecodeError"
    assert error.value.evidence["output_validation_error_type"] == "JSONDecodeError"


def test_live_supervisor_graph_completes_with_worker_role_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import multi_agent

    replies = [
        (SupervisorWorkerPlan(worker_roles=["destination_research"]), {"call_kind": "plan"}),
        (
            SupervisorNextAction(action="DISPATCH", worker_role="destination_research"),
            {"call_kind": "dispatch"},
        ),
        (SupervisorNextAction(action="FINISH"), {"call_kind": "finish"}),
    ]
    expected_evidence_labels = ["plan", "dispatch", "finish"]

    def fake_invoke_live_structured(
        _settings, output_schema, system_prompt, _prompt, _run_id, *, call_kind
    ):
        assert "worker_role" in system_prompt
        assert replies
        call_index = len(expected_evidence_labels) - len(replies)
        output, evidence = replies.pop(0)
        assert isinstance(output, output_schema)
        assert evidence["call_kind"] == expected_evidence_labels[call_index]
        assert call_kind.startswith("multiagent_supervisor_")
        return output, evidence

    def fake_reserve_model_call(self) -> bool:
        with self.lock:
            self.model_call_count += 1
        return True

    def fake_worker(role, _request_data, budget):
        assert budget.reserve_agent_call(role)
        return {
            "role": role,
            "status": "completed",
            "candidate_cities": ["rotorua"],
            "evidence": [{"source": "offline-live-path-probe"}],
            "tool_observations": [],
            "attempt_count": 1,
        }

    monkeypatch.setattr(multi_agent, "invoke_live_structured", fake_invoke_live_structured)
    monkeypatch.setattr(SharedExecutionBudget, "reserve_model_call", fake_reserve_model_call)
    monkeypatch.setattr(multi_agent, "_run_research_worker", fake_worker)
    events = []
    result = run_multi_agent_pattern(
        SUPERVISOR_WORKERS,
        _request(),
        max_tool_calls=3,
        max_agent_calls=18,
        max_supervisor_turns=12,
        max_model_calls=12,
        live_model_settings=Settings(),
        live_run_id="offline-supervisor-live-path-probe",
        event_sink=lambda *event: events.append(event),
    )

    assert result["status"] == "completed"
    assert result["solver_outcome"] in {"OPTIMAL", "FEASIBLE"}
    assert [item["role"] for item in result["worker_results"]] == ["destination_research"]
    assert result["model_call_count"] == 3
    assert result["supervisor_turn_count"] == 3
    assert not replies
    assert any(event[0] == "agent.node.completed" for event in events)


def test_tracked_node_emits_failure_type_before_propagating() -> None:
    budget = SharedExecutionBudget(max_tool_calls=1, max_agent_calls=1, max_supervisor_turns=1, worker_timeout_ms=100)
    events = []

    def fail(_state):
        raise RuntimeError("synthetic dispatch failure")

    node = _tracked_node(
        "supervisor_dispatch",
        fail,
        budget,
        lambda *event: events.append(event),
    )
    with pytest.raises(RuntimeError, match="synthetic dispatch failure"):
        node({})

    assert [event[0] for event in events] == ["agent.node.started", "agent.node.failed"]
    assert events[-1][3] == {"failure_type": "RuntimeError"}


def test_sequential_retry_recovers_injected_transient_failure() -> None:
    scenario = {
        "failure_injection": {"tool_name": "search_places", "fail_count": 1},
    }
    result = run_multi_agent_pattern(SEQUENTIAL_SPECIALISTS, _request(), scenario)
    attempts = [item for item in result["observations"] if item["name"] == "search_places"]

    assert [item["status"] for item in attempts] == ["failed", "succeeded"]
    assert result["duplicate_tool_call_count"] == 1
    assert result["tool_call_count"] == 4


def test_supervisor_failure_recovery_respects_retry_bound() -> None:
    scenario = {
        "failure_injection": {"tool_name": "get_route_options", "fail_count": 3},
    }
    result = run_multi_agent_pattern(SUPERVISOR_WORKERS, _request(), scenario)
    attempts = [item for item in result["observations"] if item["name"] == "get_route_options"]

    assert [item["status"] for item in attempts] == ["failed", "failed"]
    assert result["duplicate_tool_call_count"] == 1
    assert result["tool_call_count"] <= 8


def test_live_parallel_workers_do_not_retry_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import multi_agent

    worker_calls: list[str] = []

    def failed_worker(role: str, _request_data: dict, _budget: SharedExecutionBudget) -> dict:
        worker_calls.append(role)
        return {"role": role, "status": "failed", "tool_observations": [], "attempt_count": 1}

    monkeypatch.setattr(multi_agent, "_run_research_worker", failed_worker)
    result = run_multi_agent_pattern(
        PARALLEL_RESEARCH_WORKERS,
        _request(),
        live_model_settings=Settings(),
        live_run_id="persisted-run-for-unit-test",
    )

    assert sorted(worker_calls) == sorted(["destination_research", "transportation", "accommodation"])
    assert len(result["worker_results"]) == 3
    assert all(item["attempt_count"] == 1 for item in result["worker_results"])
    assert result["model_call_count"] == 0


def test_live_sequential_workers_execute_only_request_scoped_local_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import multi_agent

    tool_choices = {
        "multiagent_worker_destination_research": ("search_places", lambda context: {"city": context["destination"]}),
        "multiagent_worker_transportation": (
            "get_route_options",
            lambda context: {
                "origin": context["origin"],
                "destination": context["destination"],
                "transportation": context["transportation"],
            },
        ),
        "multiagent_worker_accommodation": (
            "search_accommodation",
            lambda context: {
                "destination": context["destination"],
                "nights": context["nights"],
                "travellers": context["travellers"],
            },
        ),
    }

    def fake_invoke_live_agent(messages, _settings, _run_id, *, call_kind, **_kwargs):
        payload = json.loads(messages[-1].content)
        name, arguments = tool_choices[call_kind]
        return AIMessage(
            content="",
            tool_calls=[{"name": name, "args": arguments(payload["task_context"]), "id": f"fake-{call_kind}"}],
            response_metadata={
                "model_attempt_id": f"attempt-{call_kind}",
                "provider_request_id": f"request-{call_kind}",
                "provider_response_id": f"response-{call_kind}",
            },
        )

    monkeypatch.setattr(multi_agent, "invoke_live_agent", fake_invoke_live_agent)
    result = run_multi_agent_pattern(
        SEQUENTIAL_SPECIALISTS,
        _request(),
        live_model_settings=Settings(),
        live_run_id="persisted-run-for-unit-test",
    )

    assert result["status"] == "completed"
    assert result["model_call_count"] == 3
    assert result["tool_call_count"] == 3
    assert all(item["status"] == "succeeded" for item in result["observations"])
    assert {item["data_mode"] for item in result["observations"]} <= {
        "STATIC_REFERENCE_DATA",
        "SIMULATED_DATA",
    }


def test_workers_share_the_batch_budget_across_execution_ledgers() -> None:
    ledger = SharedBatchLedger(max_tool_calls=1, max_agent_calls=1)
    first = SharedExecutionBudget(8, 24, 16, 5000, batch_ledger=ledger)
    second = SharedExecutionBudget(8, 24, 16, 5000, batch_ledger=ledger)

    assert first.reserve_agent_call("destination_research")
    assert first.reserve_tool_call()
    assert not second.reserve_agent_call("transportation")
    assert not second.reserve_tool_call()
    assert ledger.snapshot() == {
        "max_tool_calls": 1,
        "max_agent_calls": 1,
        "tool_call_count": 1,
        "agent_call_count": 1,
        "execution_count": 0,
    }


def test_parallel_pattern_runs_worker_tool_calls_concurrently(monkeypatch: pytest.MonkeyPatch) -> None:
    names = ("search_places", "get_route_options", "search_accommodation")
    for name in names:
        tool = TOOL_REGISTRY[name]
        original = tool.func

        def delayed(*args, _original=original, **kwargs):
            time.sleep(0.04)
            return _original(*args, **kwargs)

        monkeypatch.setattr(tool, "func", delayed)

    result = run_multi_agent_pattern(PARALLEL_RESEARCH_WORKERS, _request())

    assert result["status"] == "completed"
    assert len([item for item in result["observations"] if item["status"] == "succeeded"]) == 3
    assert result["parallel_efficiency"] is not None
    assert result["parallel_efficiency"] > 0.55


def test_cancellation_before_start_does_not_dispatch_workers() -> None:
    result = run_multi_agent_pattern(PARALLEL_RESEARCH_WORKERS, _request(), cancel_check=lambda: True)

    assert result["status"] == "cancelled"
    assert result["tool_call_count"] == 0
    assert result["agent_call_count"] == 0


def test_product_strategy_is_explicit_and_reflection_is_not_combined_with_multi_agent() -> None:
    request = _request()
    assert request.planning_strategy == "SINGLE_AGENT_LANGGRAPH"
    multi_agent_request = request.model_copy(update={"planning_strategy": SEQUENTIAL_SPECIALISTS})
    assert multi_agent_request.planning_strategy == SEQUENTIAL_SPECIALISTS
    with pytest.raises(ValueError, match="Reflection rounds can only be used"):
        TripRequest.model_validate(
            {
                **request.model_dump(mode="json"),
                "planning_strategy": SEQUENTIAL_SPECIALISTS,
                "reflection_rounds": 1,
            }
        )


def test_checkpointed_multi_agent_run_resumes_without_repeating_completed_worker() -> None:
    cancelled = threading.Event()
    checkpointer = MemorySaver()
    events: list[tuple[str, str]] = []

    def event_sink(event_type: str, node: str, _message: str, _data: dict) -> None:
        events.append((event_type, node))
        if event_type == "agent.node.completed" and node == "destination_research":
            cancelled.set()

    paused = run_multi_agent_pattern(
        SEQUENTIAL_SPECIALISTS,
        _request(),
        cancel_check=cancelled.is_set,
        event_sink=event_sink,
        checkpointer=checkpointer,
        thread_id="multi-agent-resume-test",
    )
    assert paused["status"] == "cancelled"
    assert paused["tool_call_count"] == 1
    assert len(paused["worker_results"]) == 1

    cancelled.clear()
    resumed = run_multi_agent_pattern(
        SEQUENTIAL_SPECIALISTS,
        _request(),
        cancel_check=cancelled.is_set,
        event_sink=event_sink,
        checkpointer=checkpointer,
        thread_id="multi-agent-resume-test",
        resume=True,
    )

    assert resumed["status"] == "completed"
    assert resumed["tool_call_count"] == 3
    assert resumed["agent_call_count"] == 6
    assert len(resumed["worker_results"]) == 3
    assert sum(event_type == "tool.call" for event_type, _node in events) == 3
    assert all(item["passed"] for item in resumed["validation_results"])


def test_worker_timeout_is_reported_as_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = TOOL_REGISTRY["search_places"]
    original = tool.func
    release = threading.Event()
    started = threading.Event()
    worker_finished = threading.Event()

    def slow(*args, **kwargs):
        started.set()
        release.wait(timeout=10)
        worker_finished.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(tool, "func", slow)
    try:
        result = run_multi_agent_pattern(
            SEQUENTIAL_SPECIALISTS,
            _request(),
            max_tool_calls=4,
            worker_timeout_ms=10,
        )
        assert started.is_set()
        assert not worker_finished.is_set(), "The planner returned only after the blocked tool finished."
    finally:
        release.set()
    place_attempts = [item for item in result["observations"] if item["name"] == "search_places"]

    assert len(place_attempts) == 2
    assert all("timeout" in item["result"]["error"].lower() for item in place_attempts)


def test_cancellation_interrupts_wait_for_a_running_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = TOOL_REGISTRY["search_places"]
    original = tool.func
    release = threading.Event()
    started = threading.Event()
    cancelled = threading.Event()

    def slow(*args, **kwargs):
        started.set()
        release.wait(timeout=1)
        return original(*args, **kwargs)

    monkeypatch.setattr(tool, "func", slow)
    def cancel_after_tool_starts() -> None:
        started.wait()
        cancelled.set()

    timer = threading.Thread(target=cancel_after_tool_starts, daemon=True)
    timer.start()
    started_at = time.perf_counter()
    try:
        result = run_multi_agent_pattern(
            SEQUENTIAL_SPECIALISTS,
            _request(),
            worker_timeout_ms=2_000,
            cancel_check=cancelled.is_set,
        )
    finally:
        release.set()
        timer.join(timeout=0.5)
    assert started.is_set()
    assert result["status"] == "cancelled"
    assert time.perf_counter() - started_at < 0.5
    assert result["tool_call_count"] == 1


def test_multi_agent_evaluation_uses_the_shared_frozen_dataset() -> None:
    report = evaluate_multi_agent_dataset("planning-research-v1", SUPERVISOR_WORKERS)
    summary = report["summary"]

    assert summary["scenario_count"] == 72
    assert summary["dataset_sha256"] == dataset_sha256("planning-research-v1")
    assert len(report["results"]) == 72
    assert summary["task_success_rate"] == 1.0
    assert summary["hard_constraint_violation_rate"] == 0.0
    assert summary["shared_budget_per_scenario"]["workers_share_one_ledger"] is True
    assert summary["total_model_call_count"] == 0
    assert summary["live_model_validation"] == "NOT_TESTED"
    assert "cannot forcibly stop" in summary["worker_timeout_semantics"]
    batch_budget = summary["shared_batch_budget"]
    assert batch_budget["workers_share_one_ledger"] is True
    assert batch_budget["tool_call_count"] == summary["total_tool_call_count"]
    assert batch_budget["agent_call_count"] == summary["total_agent_call_count"]
    assert batch_budget["execution_count"] == 72 + sum(
        row["metrics"]["replanning_success"] is not None for row in report["results"]
    )
    assert summary["total_tool_call_count"] == sum(row["metrics"]["tool_call_count"] for row in report["results"])
    assert summary["total_agent_call_count"] == sum(row["metrics"]["agent_call_count"] for row in report["results"])


def test_multi_agent_research_v2_marks_unavailable_dimensions_not_tested() -> None:
    report = evaluate_multi_agent_dataset(
        "planning-research-v2",
        SUPERVISOR_WORKERS,
        selected_split="VALIDATION",
    )

    assert report["summary"]["scenario_count"] == 34
    assert report["summary"]["scored_scenario_count"] == 26
    assert report["summary"]["not_tested_scenario_count"] == 8
    not_tested = [
        row for row in report["results"] if row["metrics"]["research_status"].startswith("NOT_TESTED")
    ]
    assert len(not_tested) == 8
    assert all(row["metrics"]["task_success"] is None for row in not_tested)
    assert all(row["success"] is False for row in not_tested)
    trajectory = next(row["metrics"]["trajectory"] for row in report["results"] if row["metrics"]["scorable_offline"])
    assert trajectory["agent_configuration"]["strategy"] == SUPERVISOR_WORKERS
    assert trajectory["state_transitions"]
    assert trajectory["validation"]
    assert trajectory["reasoning_capture"].startswith("observable summaries only")


def test_multi_agent_api_requires_shared_planning_dataset() -> None:
    assert EvaluationCreate(
        dataset_version="planning-research-v1",
        strategy=PARALLEL_RESEARCH_WORKERS,
    ).strategy == PARALLEL_RESEARCH_WORKERS
    with pytest.raises(ValueError, match="planning-research-v1"):
        EvaluationCreate(dataset_version="nz-reference-v1", strategy=PARALLEL_RESEARCH_WORKERS)
