from __future__ import annotations

import hashlib
import json
import statistics
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.memory.context import (
    CONTEXT_STRATEGIES,
    LEGACY_MEMORY_STRATEGIES,
    build_context_preview,
    canonical_key,
)
from app.memory.schemas import ContextPreviewRequest

DATASET_PATH = Path(__file__).with_name("datasets") / "memory-context-v1.json"
DATASET_VERSION = "memory-context-v1"


def load_memory_dataset() -> tuple[dict[str, Any], str]:
    raw = DATASET_PATH.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _rate(values: list[float | None]) -> float | None:
    applicable = [value for value in values if value is not None]
    return round(statistics.mean(applicable), 4) if applicable else None


def evaluate_memory_context_dataset() -> dict[str, Any]:
    dataset, dataset_sha = load_memory_dataset()
    as_of = datetime.fromisoformat(dataset["as_of"])
    fixture = dataset["context_fixture"]
    rows: list[dict[str, Any]] = []

    for scenario in dataset["scenarios"]:
        records = scenario["memories"]
        expected_ids = set(scenario["expected_relevant_memory_ids"])
        expected_preferences = {
            canonical_key(key): value for key, value in scenario.get("expected_preferences", {}).items()
        }
        forbidden_preferences = {
            canonical_key(key) for key in scenario.get("forbidden_preferences", [])
        }
        for memory_strategy in LEGACY_MEMORY_STRATEGIES:
            full_request = ContextPreviewRequest(
                goal=scenario["goal"],
                current_request=scenario["current_request"],
                requested_preference_keys=scenario["requested_preference_keys"],
                messages=fixture["messages"],
                tool_results=fixture["tool_results"],
                current_plan=fixture["current_plan"],
                permissions=fixture["permissions"],
                tool_sources=fixture["tool_sources"],
                task_state=fixture["task_state"],
                memory_strategy=memory_strategy,
                context_strategy="FULL_HISTORY",
                token_budget=100_000,
                as_of=as_of,
            )
            full_preview = build_context_preview(
                full_request, records, now=as_of, include_embeddings=False
            )
            full_tokens = full_preview["estimated_tokens_char_over_4"]

            for context_strategy in CONTEXT_STRATEGIES:
                request = full_request.model_copy(update={"context_strategy": context_strategy})
                started = time.perf_counter()
                preview = build_context_preview(
                    request, records, now=as_of, include_embeddings=False
                )
                latency_ms = (time.perf_counter() - started) * 1000
                returned_ids = {
                    str(record["id"]) for record in preview["context"]["memories"] if record.get("id")
                }
                true_positives = len(returned_ids.intersection(expected_ids))
                precision = true_positives / len(returned_ids) if returned_ids else 1.0
                recall = true_positives / len(expected_ids) if expected_ids else 1.0
                preferences = preview["effective_preferences"]
                preference_matches = all(preferences.get(key) == value for key, value in expected_preferences.items())
                preference_matches = preference_matches and not any(key in preferences for key in forbidden_preferences)
                preference_applicable = bool(expected_preferences or forbidden_preferences)
                constraint_preservation = all(preview["preservation"].values())
                stale_ids = set(scenario.get("stale_memory_ids", []))
                stale_returned = len(returned_ids.intersection(stale_ids))
                stale_rate = stale_returned / len(returned_ids) if returned_ids else 0.0
                token_count = preview["estimated_tokens_char_over_4"]

                rows.append(
                    {
                        "scenario_id": scenario["scenario_id"],
                        "memory_strategy": memory_strategy,
                        "context_strategy": context_strategy,
                        "task_success": bool(
                            preference_matches and constraint_preservation and recall == 1.0
                        ),
                        "preference_matches": preference_matches if preference_applicable else None,
                        "preference_recall": recall,
                        "retrieval_accuracy": precision,
                        "irrelevant_memory_rate": 1.0 - precision,
                        "stale_memory_rate": stale_rate,
                        "stale_memory_excluded": stale_returned == 0,
                        "constraint_preservation": constraint_preservation,
                        "context_tokens_char_over_4": token_count,
                        "full_history_tokens_char_over_4": full_tokens,
                        "context_token_reduction_rate": round(max(0.0, (full_tokens - token_count) / full_tokens), 4),
                        "latency_ms": round(latency_ms, 4),
                        "retrieved_memory_ids": sorted(returned_ids),
                        "memory_conflict_count": len(preview["memory_conflicts"]),
                        "model_call_count": 0,
                        "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
                        "live_model_validation": "NOT_TESTED",
                    }
                )

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((row["memory_strategy"], row["context_strategy"]), []).append(row)
    summaries = [
        {
            "memory_strategy": memory_strategy,
            "context_strategy": context_strategy,
            "scenario_count": len(group),
            "task_success_rate": _rate([float(row["task_success"]) for row in group]),
            "preference_recall": _rate([row["preference_recall"] for row in group]),
            "preference_satisfaction_rate": _rate(
                [float(row["preference_matches"]) if row["preference_matches"] is not None else None for row in group]
            ),
            "retrieval_accuracy": _rate([row["retrieval_accuracy"] for row in group]),
            "irrelevant_memory_rate": _rate([row["irrelevant_memory_rate"] for row in group]),
            "stale_memory_rate": _rate([row["stale_memory_rate"] for row in group]),
            "stale_memory_exclusion_rate": _rate([float(row["stale_memory_excluded"]) for row in group]),
            "constraint_preservation_rate": _rate([float(row["constraint_preservation"]) for row in group]),
            "mean_context_token_reduction_rate": _rate([row["context_token_reduction_rate"] for row in group]),
            "mean_context_tokens_char_over_4": _rate([float(row["context_tokens_char_over_4"]) for row in group]),
            "mean_latency_ms": _rate([row["latency_ms"] for row in group]),
            "model_call_count": 0,
            "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
            "live_model_validation": "NOT_TESTED",
        }
        for (memory_strategy, context_strategy), group in sorted(grouped.items())
    ]

    return {
        "run_id": str(uuid4()),
        "created_at": datetime.now().astimezone().isoformat(),
        "dataset_version": dataset["version"],
        "dataset_sha256": dataset_sha,
        "dataset_license": dataset["license"],
        "dataset_scenario_count": len(dataset["scenarios"]),
        "memory_strategies": list(LEGACY_MEMORY_STRATEGIES),
        "context_strategies": list(CONTEXT_STRATEGIES),
        "retrieval_method": "DETERMINISTIC_KEYWORD_OVERLAP; no embedding model",
        "token_estimator": "UTF-8 JSON character count divided by four; approximate, not provider token usage",
        "model_call_count": 0,
        "input_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "output_tokens": "NOT_AVAILABLE_NO_MODEL_CALL",
        "estimated_cost_usd": "NOT_APPLICABLE_NO_MODEL_CALL",
        "live_model_validation": "NOT_TESTED",
        "summaries": summaries,
        "results": rows,
    }


def evaluation_csv(result: dict[str, Any]) -> str:
    import csv
    import io

    fields = [key for key, value in result["results"][0].items() if not isinstance(value, list)]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for row in result["results"]:
        writer.writerow({key: row[key] for key in fields})
    return buffer.getvalue()
