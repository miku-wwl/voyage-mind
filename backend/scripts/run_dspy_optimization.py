from __future__ import annotations

import argparse
import json
import os
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.evaluation.datasets import dataset_sha256
from app.evaluation.dspy_optimization import (
    APPROVED_DSPY_MODEL,
    MAX_MODEL_OUTPUT_TOKENS,
    MIN_REASONING_OUTPUT_TOKENS,
    OFFICIAL_OPENAI_API_BASE,
    build_budget_guarded_dspy_lm,
    build_dspy_constraint_program,
    build_dspy_examples,
    build_dspy_gepa_optimizer,
    build_dspy_optimization_plan,
    dspy_constraint_extraction_metric,
)

DEFAULT_MODEL = APPROVED_DSPY_MODEL


def _source_sha() -> str:
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if dirty:
        raise RuntimeError("Commit all source and dataset changes before running DSPy optimization.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _score(program: Any, examples: list[Any], lm: Any) -> dict[str, Any]:
    import dspy

    scores = []
    with dspy.context(lm=lm):
        for example in examples:
            prediction = program(task_goal=example.task_goal)
            scores.append(dspy_constraint_extraction_metric(example, prediction))
    return {
        "example_count": len(scores),
        "mean_constraint_field_accuracy": round(sum(scores) / max(1, len(scores)), 4),
        "scorable_field_count": 13,
    }


def run_optimization(output_path: Path) -> dict[str, Any]:
    # Fail before importing a provider client or making any billable request when the
    # candidate is not tied to an immutable, committed source snapshot.
    source_sha = _source_sha()
    if os.environ.get("VOYAGEMIND_DSPY_LIVE_AUTHORIZED", "").lower() != "true":
        raise RuntimeError("PENDING_AUTHORIZATION: set the dedicated authorization flag after explicit budget approval.")
    api_key = os.environ.get("VOYAGEMIND_DSPY_API_KEY", "")
    if not api_key:
        raise RuntimeError("VOYAGEMIND_DSPY_API_KEY is required; no generic or other-project key is read.")
    api_base = os.environ.get("VOYAGEMIND_DSPY_API_BASE", OFFICIAL_OPENAI_API_BASE)
    if api_base.rstrip("/") != OFFICIAL_OPENAI_API_BASE:
        raise RuntimeError("This runner allows only the official OpenAI API endpoint.")

    model = os.environ.get("VOYAGEMIND_DSPY_MODEL", DEFAULT_MODEL)
    if model != APPROVED_DSPY_MODEL:
        raise RuntimeError(f"VOYAGEMIND_DSPY_MODEL must be {APPROVED_DSPY_MODEL}.")
    max_model_calls = int(os.environ.get("VOYAGEMIND_DSPY_MAX_MODEL_CALLS", "0"))
    max_output_tokens = int(os.environ.get("VOYAGEMIND_DSPY_MAX_OUTPUT_TOKENS", "0"))
    cost_budget = Decimal(os.environ.get("VOYAGEMIND_DSPY_COST_BUDGET_USD", "0"))
    input_price = Decimal(os.environ.get("VOYAGEMIND_DSPY_INPUT_USD_PER_MILLION_TOKENS", "0"))
    output_price = Decimal(os.environ.get("VOYAGEMIND_DSPY_OUTPUT_USD_PER_MILLION_TOKENS", "0"))
    if max_model_calls < 1:
        raise RuntimeError("An explicit positive model-call limit is required.")
    if not MIN_REASONING_OUTPUT_TOKENS <= max_output_tokens <= MAX_MODEL_OUTPUT_TOKENS:
        raise RuntimeError(
            "The approved reasoning model output limit must be between 16000 and 128000 tokens."
        )

    import dspy

    if dspy.__version__ != "3.5.0":
        raise RuntimeError(f"DSPy version must be pinned to 3.5.0; found {dspy.__version__}.")

    trainset = build_dspy_examples("planning-research-v2", "TRAIN")
    development_set = build_dspy_examples("planning-research-v2", "DEVELOPMENT")
    validation_set = build_dspy_examples(
        "planning-research-v2", "VALIDATION", candidate_frozen=True
    )
    validation_call_reserve = 2 * len(validation_set)
    optimizer_call_limit = max_model_calls - validation_call_reserve
    if optimizer_call_limit < 1:
        raise RuntimeError(
            f"At least {validation_call_reserve + 1} model calls are required to reserve "
            "one optimization call and a complete baseline/candidate validation pass."
        )
    optimizer_budget = cost_budget * Decimal(optimizer_call_limit) / Decimal(max_model_calls)
    validation_budget = cost_budget - optimizer_budget
    optimizer_lm = build_budget_guarded_dspy_lm(
        model=model,
        api_key=api_key,
        api_base=api_base.rstrip("/"),
        max_model_calls=optimizer_call_limit,
        cost_budget_usd=optimizer_budget,
        input_usd_per_million_tokens=input_price,
        output_usd_per_million_tokens=output_price,
        max_output_tokens=max_output_tokens,
    )
    validation_lm = build_budget_guarded_dspy_lm(
        model=model,
        api_key=api_key,
        api_base=api_base.rstrip("/"),
        max_model_calls=validation_call_reserve,
        cost_budget_usd=validation_budget,
        input_usd_per_million_tokens=input_price,
        output_usd_per_million_tokens=output_price,
        max_output_tokens=max_output_tokens,
    )
    baseline = build_dspy_constraint_program()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    candidate_path = output_path.with_suffix(".candidate.json")
    result: dict[str, Any] = {
        "status": "RUNNING",
        "dataset_version": "planning-research-v2",
        "dataset_sha256": dataset_sha256("planning-research-v2"),
        "source_git_sha": source_sha,
        "optimizer": "DSPy GEPA 3.5.0",
        "model_identifier": model,
        "prompt_version": "manual-baseline-vs-gepa-candidate",
        "train_examples": len(trainset),
        "development_examples": len(development_set),
        "validation_examples": len(validation_set),
        "held_out_test_accessed": False,
        "model_call_limit": max_model_calls,
        "optimizer_model_call_limit": optimizer_call_limit,
        "validation_model_call_reserve": validation_call_reserve,
        "budget_cap_usd": str(cost_budget),
        "budget_guard": {
            "optimizer": optimizer_lm.budget_snapshot(),
            "validation": validation_lm.budget_snapshot(),
        },
        "candidate_artifact": str(candidate_path),
        "confirmed_billing_usd": "NOT_AVAILABLE_FROM_LOCAL_RESERVATION",
        "known_limitations": [
            "This script requires a dedicated authorization flag and explicit API key and budget.",
            "The local byte-based input reservation is conservative but cannot replace the provider invoice.",
            "No held-out test result is produced by this optimization run.",
            "Optimizer metric calls and provider model calls are different counts; the provider-call ledger is the hard spend stop.",
        ],
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    try:
        optimizer = build_dspy_gepa_optimizer(max_metric_calls=optimizer_call_limit)
        with dspy.context(lm=optimizer_lm):
            candidate = optimizer.compile(
                student=build_dspy_constraint_program(),
                trainset=trainset,
                valset=development_set,
            )

        # Validation is opened only after GEPA returns a frozen candidate; held-out data are never loaded.
        baseline_metrics = _score(baseline, validation_set, validation_lm)
        candidate_metrics = _score(candidate, validation_set, validation_lm)
        candidate.save(str(candidate_path))
        result["status"] = "COMPLETED_VALIDATION_ONLY"
        result["baseline_validation_metrics"] = baseline_metrics
        result["optimized_validation_metrics"] = candidate_metrics
    except Exception as error:
        result["status"] = "FAILED_OR_BUDGET_LIMIT_REACHED"
        result["error_type"] = type(error).__name__
        result["error_message"] = "Provider error details omitted; inspect the provider dashboard and local logs."

    result["budget_guard"] = {
        "optimizer": optimizer_lm.budget_snapshot(),
        "validation": validation_lm.budget_snapshot(),
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare or explicitly run a budget-guarded DSPy GEPA prompt experiment."
    )
    parser.add_argument("--execute", action="store_true", help="Requires dedicated authorization and budget variables.")
    parser.add_argument("--output", type=Path, default=Path("work/dspy_optimization_result.json"))
    args = parser.parse_args()
    if not args.execute:
        plan = build_dspy_optimization_plan()
        plan["execution_status"] = "NOT_EXECUTED"
        plan["runner"] = "--execute is required; no model client was constructed."
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    print(json.dumps(run_optimization(args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
