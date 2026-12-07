from __future__ import annotations

import csv
import hashlib
from decimal import Decimal

import pytest

from app.agent.multi_agent import (
    SUPERVISOR_PLAN_OUTPUT_EXAMPLE,
    SUPERVISOR_PLAN_OUTPUT_FIELD,
    SUPERVISOR_PLAN_SYSTEM_PROMPT,
)
from app.config.settings import Settings
from scripts.run_live_memory_multiagent_gate_e import (
    CONTEXT_FIXTURE_PATH,
    EXPECTED_CONTEXT_FIXTURE_SHA256,
    EXPECTED_PROTOCOL_SHA256,
    _aggregate,
    _gate_e_phase_remaining,
    _gate_e_run_fields,
    _load_protocol,
    _normalized_text_sha256,
    _write_csv,
)
from scripts.run_live_planning_comparison import _balance_check, _model_catalog_check


def test_gate_e_run_metadata_uses_the_process_local_live_provider() -> None:
    configured = Settings().model_copy(
        update={"model_provider": "DEEPSEEK_API", "model_name": "deepseek-flash"}
    )

    run_fields = _gate_e_run_fields(configured)

    assert run_fields["model_provider"] == "DEEPSEEK_API"
    assert run_fields["model_name"] == "deepseek-flash"
    assert run_fields["budget_batch_id"] == "voyagemind-v2.0-deepseek-gate-e-memory-multiagent-v5"
    assert str(run_fields["model_budget_cap_usd"]) == "0.015000"


def test_gate_e_v5_protocol_digest_mismatch_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "scripts.run_live_memory_multiagent_gate_e.EXPECTED_PROTOCOL_SHA256",
        "0" * 64,
    )
    with pytest.raises(RuntimeError, match="differs from the committed runner protocol"):
        _load_protocol()


def test_gate_e_v5_protocol_and_context_hashes_are_line_ending_independent(tmp_path) -> None:
    protocol, protocol_digest, _fixture = _load_protocol()
    crlf_file = tmp_path / "windows-lines.json"
    crlf_file.write_bytes(b'{"ok":true}\r\n')

    assert protocol["study_id"] == "voyagemind-v2.0-memory-multiagent-live-v5-supervisor-output-key"
    assert protocol_digest == EXPECTED_PROTOCOL_SHA256
    assert _normalized_text_sha256(CONTEXT_FIXTURE_PATH) == EXPECTED_CONTEXT_FIXTURE_SHA256
    assert _normalized_text_sha256(crlf_file) == hashlib.sha256(b'{"ok":true}\n').hexdigest()


def test_gate_e_v5_cap_uses_only_remaining_original_phase_budget() -> None:
    ledger_batches = [
        {"estimated_cost_usd": "0.000000", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001949", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001848", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.006294", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
    ]
    database_batches = [
        {"estimated_cost_usd": "0.000000", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001949", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.001848", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
        {"estimated_cost_usd": "0.006294", "reserved_cost_usd": "0", "unknown_cost_usd": "0"},
    ]

    assert _gate_e_phase_remaining(ledger_batches, database_batches) == Decimal("0.109909")


def test_gate_e_balance_preflight_uses_its_registered_batch_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    available_usd = Decimal("0.250000")
    monkeypatch.setattr(
        "scripts.run_live_planning_comparison.httpx.get",
        lambda *_args, **_kwargs: SimpleNamespace(
            status_code=200,
            json=lambda: {
                "is_available": True,
                "balance_infos": [
                    {"currency": "USD", "total_balance": str(available_usd)},
                ],
            },
        ),
    )
    configured = Settings(_env_file=None, deepseek_api_key="synthetic-test-key")

    evidence, balance = _balance_check(configured, batch_cap_usd=Decimal("0.109909"))

    assert evidence["minimum_required_usd_equivalent"] == "0.219818"
    assert evidence["two_times_batch_cap_satisfied"] is True
    assert balance == available_usd
    with pytest.raises(RuntimeError, match="USD 0.500000"):
        _balance_check(configured)


def test_gate_e_model_catalog_preflight_checks_model_and_output_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        "scripts.run_live_planning_comparison.httpx.get",
        lambda *_args, **_kwargs: SimpleNamespace(
            status_code=200,
            json=lambda: {
                "data": [
                    {"id": "deepseek-flash", "context_window": 128_000, "max_output_tokens": 8_000}
                ]
            },
        ),
    )
    configured = Settings(
        _env_file=None,
        deepseek_api_key="synthetic-test-key",
        model_name="deepseek-flash",
        max_output_tokens=500,
    )

    evidence = _model_catalog_check(configured)

    assert evidence["model_available"] is True
    assert evidence["context_window"] == 128_000
    assert evidence["required_output_tokens"] == 500


def test_supervisor_plan_prompt_names_the_required_json_property() -> None:
    assert SUPERVISOR_PLAN_OUTPUT_FIELD == "worker_roles"
    assert SUPERVISOR_PLAN_OUTPUT_EXAMPLE == '{"worker_roles":["destination_research"]}'
    assert "worker_roles" in SUPERVISOR_PLAN_SYSTEM_PROMPT
    assert "selected_roles" in SUPERVISOR_PLAN_SYSTEM_PROMPT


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
