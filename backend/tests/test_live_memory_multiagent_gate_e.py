from __future__ import annotations

import csv
from decimal import Decimal

from app.config.settings import Settings
from scripts.run_live_memory_multiagent_gate_e import (
    _aggregate,
    _gate_e_phase_remaining,
    _gate_e_run_fields,
    _load_protocol,
    _planned_arms,
    _write_csv,
)


def test_gate_e_run_metadata_uses_the_process_local_live_provider() -> None:
    configured = Settings().model_copy(
        update={"model_provider": "DEEPSEEK_API", "model_name": "deepseek-flash"}
    )

    run_fields = _gate_e_run_fields(configured)

    assert run_fields["model_provider"] == "DEEPSEEK_API"
    assert run_fields["model_name"] == "deepseek-flash"
    assert run_fields["budget_batch_id"] == "voyagemind-v2.0-deepseek-gate-e-memory-multiagent-v4"
    assert str(run_fields["model_budget_cap_usd"]) == "0.015000"


def test_gate_e_v3_only_plans_cases_without_v2_model_exposure() -> None:
    protocol, _, _ = _load_protocol()

    assert [case["id"] for case in protocol["memory_cases"]] == ["confirmed-transport-conflict-03"]
    assert [case["id"] for case in protocol["multiagent_cases"]] == [
        "multiagent-auckland-rotorua-01",
        "multiagent-queenstown-te-anau-02",
    ]
    assert all(
        arm["scenario_id"]
        not in {"semantic-green-spaces-01", "current-request-transport-override-02"}
        for arm in _planned_arms(protocol)
    )
    assert protocol["memory_prompt_constraints"]["summary_max_chars"] == 300


def test_gate_e_v3_cap_uses_only_remaining_original_phase_budget() -> None:
    ledger_batches = [
        {"estimated_cost_usd": "0.000000", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001949", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001848", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
    ]
    database_batches = [
        {"estimated_cost_usd": "0.000000", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001949", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001848", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
    ]

    assert _gate_e_phase_remaining(ledger_batches, database_batches) == Decimal("0.116203")


def test_gate_e_failure_rows_without_decisions_aggregate_and_export(tmp_path) -> None:
    record = {
        "phase": "MEMORY_CONTEXT",
        "scenario_id": "synthetic-case-01",
        "strategy_id": "MEMORY_NO_MEMORY_RELEVANT_MEMORY_RETRIEVAL",
        "memory_strategy": "NO_MEMORY",
        "context_strategy": "RELEVANT_MEMORY_RETRIEVAL",
        "run_status": "failed",
        "failure_type": "ModelBudgetError",
        "decision_evaluation": None,
        "retrieval_evaluation": None,
        "metrics": None,
    }

    summary = _aggregate([record])

    assert summary["summaries"] == [
        {
            "dimension": "NO_MEMORY",
            "strategy": "RELEVANT_MEMORY_RETRIEVAL",
            "run_count": 1,
            "task_success_rate": None,
            "mean_retrieval_precision": None,
            "mean_retrieval_recall": None,
            "hard_constraint_match_rate": None,
            "mean_model_calls": None,
            "mean_tool_calls": None,
            "mean_input_tokens": None,
            "mean_output_tokens": None,
            "estimated_cost_usd": "0",
            "mean_latency_ms": None,
        }
    ]

    csv_path = tmp_path / "gate-e.csv"
    _write_csv(csv_path, [record])
    with csv_path.open(encoding="utf-8", newline="") as handle:
        exported = list(csv.DictReader(handle))
    assert len(exported) == 1
    assert exported[0]["run_status"] == "failed"
    assert exported[0]["failure_type"] == "ModelBudgetError"
