from __future__ import annotations

import csv

from app.config.settings import Settings
from scripts.run_live_memory_multiagent_gate_e import (
    _aggregate,
    _gate_e_run_fields,
    _write_csv,
)


def test_gate_e_run_metadata_uses_the_process_local_live_provider() -> None:
    configured = Settings().model_copy(
        update={"model_provider": "DEEPSEEK_API", "model_name": "deepseek-flash"}
    )

    run_fields = _gate_e_run_fields(configured)

    assert run_fields["model_provider"] == "DEEPSEEK_API"
    assert run_fields["model_name"] == "deepseek-flash"
    assert run_fields["budget_batch_id"] == "voyagemind-v2.0-deepseek-gate-e-memory-multiagent-v2"
    assert str(run_fields["model_budget_cap_usd"]) == "0.015000"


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
