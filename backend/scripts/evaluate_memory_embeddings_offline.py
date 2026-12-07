from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, cast

from app.memory.context import CONTEXT_STRATEGIES, MEMORY_STRATEGIES, build_context_preview
from app.memory.embeddings import MODEL_DIMENSIONS, MODEL_ID, MODEL_REVISION, embed_texts
from app.memory.schemas import ContextPreviewRequest, ContextStrategy, MemoryStrategy

REPO_ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = REPO_ROOT / "backend" / "app" / "evaluation" / "datasets" / "memory-multiagent-live-v1.json"
CONTEXT_PATH = REPO_ROOT / "backend" / "app" / "memory" / "datasets" / "memory-context-v1.json"
DEFAULT_OUTPUT = REPO_ROOT / "research" / "results" / "v1.1.0" / "MEMORY_EMBEDDING_OFFLINE_DIAGNOSTIC_V1.json"
EXPECTED_PROTOCOL_SHA256 = "a869cc14bae7cb1018dc39126c2add0177145387e35dedb89c2ef65f0ca708d1"
EXPECTED_CONTEXT_SHA256 = "36c8057957d7cc8094278ebfbfc8c4df93faf99d5b223014531542bcfe567a66"
EXPECTED_MODEL_SHA256 = "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5"


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_commit() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _preview(case: Mapping[str, Any], fixture: Mapping[str, Any], strategy: str, context_strategy: str, model_path: Path) -> dict[str, Any]:
    request = ContextPreviewRequest(
        goal=case["goal"],
        current_request=case["current_request"],
        requested_preference_keys=case.get("requested_preference_keys", []),
        messages=fixture["messages"],
        tool_results=fixture["tool_results"],
        current_plan=fixture["current_plan"],
        permissions=fixture["permissions"],
        tool_sources=fixture["tool_sources"],
        task_state=fixture["task_state"],
        memory_strategy=cast(MemoryStrategy, strategy),
        context_strategy=cast(ContextStrategy, context_strategy),
        token_budget=100_000,
        as_of=datetime(2026, 12, 7, tzinfo=timezone.utc),
    )
    return build_context_preview(
        request,
        list(case["memories"]),
        embedder=lambda texts: embed_texts(texts, model_path=model_path),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the CPU-only local embedding diagnostic; makes no API calls.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    protocol_sha = _hash(PROTOCOL_PATH)
    context_sha = _hash(CONTEXT_PATH)
    if protocol_sha != EXPECTED_PROTOCOL_SHA256 or context_sha != EXPECTED_CONTEXT_SHA256:
        raise SystemExit("Registered Gate E protocol or historical context fixture hash mismatch.")
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    fixture = json.loads(CONTEXT_PATH.read_text(encoding="utf-8"))["context_fixture"]
    configured_path = os.environ.get("VOYAGEMIND_EMBEDDING_MODEL_PATH")
    model_path = Path(configured_path) if configured_path else REPO_ROOT / "work" / "voyagemind-minilm-snapshot"
    model_file = model_path / "model.onnx"
    if not model_file.is_file() or _hash(model_file) != EXPECTED_MODEL_SHA256:
        raise SystemExit("Pinned local ONNX model is missing or has an unexpected checksum.")
    rows: list[dict[str, Any]] = []
    for case in protocol["memory_cases"]:
        conditions = [(strategy, "RELEVANT_MEMORY_RETRIEVAL") for strategy in MEMORY_STRATEGIES]
        conditions.extend(
            ("HYBRID_MEMORY", strategy)
            for strategy in CONTEXT_STRATEGIES
            if strategy != "RELEVANT_MEMORY_RETRIEVAL"
        )
        expected = set(case.get("expected_relevant_memory_ids", []))
        for memory_strategy, context_strategy in conditions:
            preview = _preview(case, fixture, memory_strategy, context_strategy, model_path)
            retrieved = {
                str(item["id"])
                for item in preview["context"]["memories"]
                if isinstance(item, Mapping) and item.get("id") is not None
            }
            true_positive = len(expected & retrieved)
            precision = true_positive / len(retrieved) if retrieved else (1.0 if not expected else 0.0)
            recall = true_positive / len(expected) if expected else (1.0 if not retrieved else 0.0)
            rows.append(
                {
                    "scenario_id": case["id"],
                    "memory_strategy": memory_strategy,
                    "context_strategy": context_strategy,
                    "expected_relevant_memory_ids": sorted(expected),
                    "retrieved_memory_ids": sorted(retrieved),
                    "retrieval_precision": round(precision, 4),
                    "retrieval_recall": round(recall, 4),
                    "irrelevant_memory_count": len(retrieved - expected),
                    "memory_conflict_count": len(preview["memory_conflicts"]),
                    "approx_context_tokens_char_over_4": preview["estimated_tokens_char_over_4"],
                    "all_required_context_preserved": all(preview["preservation"].values()),
                    "embedding_method": preview["embedding_method"],
                    "embedding_scores": preview["embedding_scores"],
                    "embedding_model": preview["embedding_model"],
                    "model_call_count": 0,
                    "estimated_model_cost_usd": "0.000000",
                }
            )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[f"{row['memory_strategy']}|{row['context_strategy']}"].append(row)
    summaries = [
        {
            "condition": condition,
            "scenario_count": len(group),
            "mean_retrieval_precision": _mean([row["retrieval_precision"] for row in group]),
            "mean_retrieval_recall": _mean([row["retrieval_recall"] for row in group]),
            "total_irrelevant_memories": sum(row["irrelevant_memory_count"] for row in group),
            "all_required_context_preserved": all(row["all_required_context_preserved"] for row in group),
            "model_call_count": 0,
            "estimated_model_cost_usd": "0.000000",
        }
        for condition, group in sorted(grouped.items())
    ]
    result = {
        "study_id": "voyagemind-v2.0-memory-embedding-offline-diagnostic-v1",
        "status": "COMPLETED_OFFLINE_DIAGNOSTIC",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": _git_commit(),
        "protocol_sha256": protocol_sha,
        "context_fixture_sha256": context_sha,
        "dataset_license": protocol["license"],
        "embedding_model": {
            "id": MODEL_ID,
            "revision": MODEL_REVISION,
            "dimensions": MODEL_DIMENSIONS,
            "onnx_sha256": EXPECTED_MODEL_SHA256,
            "hosted_embedding_calls": 0,
        },
        "retrieval_policy": {
            "method": "COSINE_TOP_2_WITH_MINIMUM_SIMILARITY_FLOOR",
            "top_k": 2,
            "minimum_cosine_similarity": protocol["model_protocol"]["embedding_similarity_floor"],
        },
        "result_count": len(rows),
        "model_call_count": 0,
        "estimated_model_cost_usd": "0.000000",
        "summaries": summaries,
        "results": rows,
    }
    output = args.output.resolve()
    csv_path = output.with_suffix(".csv")
    if output.exists() or csv_path.exists():
        raise SystemExit(f"Refusing to overwrite existing diagnostic evidence: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(output)
    fields = [key for key, value in rows[0].items() if not isinstance(value, (dict, list))]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row[key] for key in fields})
    csv_path.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    result["csv_file"] = csv_path.name
    result["csv_sha256"] = _hash(csv_path)
    temp = output.with_suffix(output.suffix + ".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(output)
    print(
        json.dumps(
            {
                "status": result["status"],
                "rows": result["result_count"],
                "model_calls": 0,
                "model_cost_usd": "0.000000",
                "output": str(output),
                "csv": str(csv_path),
                "sha256": _hash(output),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
