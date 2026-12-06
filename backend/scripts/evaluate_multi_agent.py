from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from app.agent.multi_agent import MULTI_AGENT_PATTERNS
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.multi_agent import evaluate_multi_agent_dataset


def _flatten_result(result: dict[str, Any]) -> dict[str, Any]:
    metrics = result.get("metrics")
    if not isinstance(metrics, dict):
        return result
    return {
        "scenario_id": result["scenario_id"],
        "split": result["split"],
        "category": result["category"],
        "pattern": result["pattern"],
        "success": result["success"],
        **metrics,
        "failure_details": result["failure_details"],
    }


def _write_csv(path: Path, results: list[dict[str, Any]]) -> None:
    flattened = [_flatten_result(result) for result in results]
    if not flattened:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        columns = list(dict.fromkeys(key for row in flattened for key in row))
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in flattened:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                    for key, value in row.items()
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare bounded offline multi-agent orchestration patterns.")
    parser.add_argument("--dataset", default="planning-research-v1")
    parser.add_argument(
        "--split",
        type=str.upper,
        choices=("ALL", "TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST"),
        default="ALL",
    )
    parser.add_argument("--output-dir", required=True)
    arguments = parser.parse_args()
    output_dir = Path(arguments.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Importing the existing baseline here keeps the multi-agent runtime independent of API services.
    from scripts.evaluate_planning_research import current_source_sha, evaluate

    dataset = load_dataset(arguments.dataset)
    selected_scenarios = select_evaluation_scenarios(dataset, arguments.split)
    source_sha = current_source_sha()
    strategies: dict[str, dict[str, Any]] = {}
    baseline_split = None if arguments.split == "ALL" else arguments.split
    baseline = evaluate(arguments.dataset, "LANGGRAPH_FIXTURE_AGENT", baseline_split)
    strategies["LANGGRAPH_FIXTURE_AGENT"] = baseline
    for pattern in MULTI_AGENT_PATTERNS:
        report = evaluate_multi_agent_dataset(
            arguments.dataset,
            pattern,
            source_git_sha=source_sha,
            selected_split=arguments.split,
        )
        strategies[pattern] = {**report["summary"], "results": report["results"]}

    comparison = {
        "created_at": strategies[MULTI_AGENT_PATTERNS[0]]["created_at"],
        "source_git_sha": source_sha,
        "dataset_version": arguments.dataset,
        "dataset_sha256": dataset_sha256(arguments.dataset),
        "dataset_license": dataset["license"],
        "dataset_scenario_count": len(dataset["scenarios"]),
        "selected_split": arguments.split,
        "selected_scenario_count": len(selected_scenarios),
        "live_model_validation": "NOT_TESTED",
        "model_call_count": 0,
        "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
        "strategies": strategies,
    }
    json_path = output_dir / f"v0.6.0-agent-optimization-{arguments.split.lower()}-comparison.json"
    json_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary_rows = []
    for name, report in strategies.items():
        summary = report.get("summary", report)
        summary_rows.append({"strategy": name, **summary})
    summary_csv = output_dir / f"v0.6.0-agent-optimization-{arguments.split.lower()}-summary.csv"
    with summary_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        columns = [
            "strategy",
            "scenario_count",
            "scored_scenario_count",
            "not_tested_scenario_count",
            "task_success_rate",
            "hard_constraint_violation_rate",
            "failure_recovery_rate",
            "expected_failure_recovery_match_rate",
            "total_tool_call_count",
            "mean_tool_call_count",
            "total_duplicate_tool_call_count",
            "mean_duplicate_tool_call_count",
            "total_agent_call_count",
            "mean_agent_call_count",
            "mean_latency_ms",
            "mean_parallel_efficiency",
            "total_model_call_count",
            "total_fixture_decision_step_count",
            "mean_synthetic_context_token_estimate",
            "estimated_cost_usd",
            "live_model_validation",
        ]
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in summary_rows:
            writer.writerow(row)

    results = [
        result
        for report in strategies.values()
        for result in report.get("results", [])
    ]
    _write_csv(output_dir / f"v0.6.0-agent-optimization-{arguments.split.lower()}-scenario-results.csv", results)
    print(
        json.dumps(
            {
                "status": "completed",
                "dataset": arguments.dataset,
                "dataset_sha256": dataset_sha256(arguments.dataset),
                "dataset_scenarios": len(dataset["scenarios"]),
                "selected_split": arguments.split,
                "selected_scenarios": len(selected_scenarios),
                "strategy_count": len(strategies),
                "source_git_sha": source_sha,
                "json": str(json_path),
                "summary_csv": str(summary_csv),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
