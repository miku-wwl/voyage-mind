from __future__ import annotations

import json
import os
import threading
from decimal import Decimal
from typing import Any

from app.evaluation.datasets import dataset_sha256, load_dataset

REQUIRED_SPLITS = {"TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST"}
OFFICIAL_OPENAI_API_BASE = "https://api.openai.com/v1"
APPROVED_DSPY_MODEL = "openai/gpt-5.4-mini-2026-03-17"
MIN_REASONING_OUTPUT_TOKENS = 16_000
MAX_MODEL_OUTPUT_TOKENS = 128_000
EXTRACTION_FIELDS = (
    "origin",
    "destination",
    "start_date",
    "end_date",
    "travellers",
    "transportation",
    "budget_total_minor",
    "max_daily_driving_minutes",
    "max_walking_distance_km",
    "must_visit",
    "excluded_places",
    "confirmed_preferences",
    "additional_requirements",
)


def build_dspy_optimization_plan(dataset_version: str = "planning-research-v2") -> dict:
    dataset = load_dataset(dataset_version)
    scenarios = dataset.get("scenarios", [])
    by_split = {
        split: [scenario for scenario in scenarios if str(scenario.get("split", "")).upper() == split]
        for split in REQUIRED_SPLITS
    }
    if any(not rows for rows in by_split.values()):
        raise ValueError(f"Dataset {dataset_version} must contain all four research splits.")

    all_ids = [scenario.get("id") for scenario in scenarios]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("Scenario IDs must be unique across research splits.")
    goals = [scenario.get("request", {}).get("goal") for scenario in scenarios]
    if None in goals or len(goals) != len(set(goals)):
        raise ValueError("Scenario request goals must be present and unique across research splits.")
    if any(not isinstance(scenario.get("leakage_group"), str) or not scenario["leakage_group"] for scenario in scenarios):
        raise ValueError("Every research scenario must declare a leakage group.")

    split_ids = {
        split: {scenario["id"] for scenario in by_split[split]}
        for split in REQUIRED_SPLITS
    }
    split_groups = {
        split: {scenario.get("leakage_group") for scenario in by_split[split]}
        for split in REQUIRED_SPLITS
    }
    for left_index, left in enumerate(sorted(REQUIRED_SPLITS)):
        for right in sorted(REQUIRED_SPLITS)[left_index + 1 :]:
            if split_ids[left] & split_ids[right]:
                raise ValueError(f"{left} and {right} scenario IDs must be disjoint.")
            shared_groups = (split_groups[left] & split_groups[right]) - {None}
            if shared_groups:
                raise ValueError(
                    f"{left} and {right} leakage groups must be disjoint: {sorted(shared_groups)}"
                )

    train_ids = split_ids["TRAIN"]
    development_ids = split_ids["DEVELOPMENT"]

    return {
        "status": "PENDING_AUTHORIZATION",
        "execution_status": "NOT_EXECUTED",
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256(dataset_version),
        "dataset_license": dataset["license"],
        "source_git_sha": os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA", "WORKTREE_NOT_COMMITTED"),
        "optimizer": {
            "name": "DSPy GEPA",
            "version": "3.5.0",
            "max_full_evals_for_minimal_smoke": 1,
            "compile_arguments": {
                "trainset_split": "TRAIN",
                "valset_split": "DEVELOPMENT",
                "validation_split": "FROZEN_COMPARISON_CHECKPOINT_ONLY",
                "held_out_split": "DO_NOT_USE_UNTIL_CANDIDATE_FROZEN",
            },
        },
        "split_scenario_counts": {
            split: len(by_split[split])
            for split in ("TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST")
        },
        "train_scenario_ids": sorted(train_ids),
        "development_scenario_ids": sorted(development_ids),
        "validation_scenario_ids_in_plan": False,
        "held_out_scenario_ids_in_plan": False,
        "candidate_prompt_version": "NOT_CREATED",
        "model_identifier": "NOT_SELECTED",
        "live_model_calls": 0,
        "token_budget": 0,
        "estimated_cost_usd": "0",
        "confirmed_billing_usd": "NOT_AVAILABLE_NO_MODEL_CALL",
        "optimization_metrics": [
            "task_success",
            "hard_constraint_violation",
            "tool_selection_and_call_count",
            "extraction_accuracy",
            "latency",
            "estimated_cost",
        ],
        "known_scope_limits": [
            "No DSPy module was compiled because no live model or paid API budget is authorized.",
            "Token and cost limits are not applied to this preparation-only plan.",
            "Adversarial tool-content cases require an LLM and remain NOT_TESTED.",
            "Stale or incomplete travel data cases require live data and remain NOT_TESTED.",
        ],
    }


def build_dspy_constraint_program() -> Any:
    """Create a DSPy program without configuring or calling a model."""
    try:
        import dspy  # type: ignore[import-not-found, import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to build the optimizer program.") from error

    class ExtractTripConstraints(dspy.Signature):
        """Extract only explicit travel constraints from the user's task."""

        task_goal: str = dspy.InputField(desc="User-authored natural-language travel request")
        constraints_json: str = dspy.OutputField(
            desc="JSON object matching the VoyageMind TripRequest constraint fields"
        )

    return dspy.Predict(ExtractTripConstraints)


def build_dspy_examples(dataset_version: str, split: str, *, candidate_frozen: bool = False) -> list[Any]:
    """Build supervised examples from optimizer-eligible splits only."""
    normalized_split = split.upper()
    if normalized_split not in {"TRAIN", "DEVELOPMENT", "VALIDATION"}:
        raise ValueError("DSPy prompt optimization cannot read HELD_OUT_TEST or unknown splits.")
    if normalized_split == "VALIDATION" and not candidate_frozen:
        raise ValueError("VALIDATION is available only after the candidate prompt is frozen.")
    try:
        import dspy  # type: ignore[import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to construct optimization examples.") from error

    dataset = load_dataset(dataset_version)
    rows = [
        scenario
        for scenario in dataset["scenarios"]
        if str(scenario.get("split", "")).upper() == normalized_split
        and scenario.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE"
    ]
    examples = []
    for scenario in rows:
        request = scenario["request"]
        expected = {field: request.get(field) for field in EXTRACTION_FIELDS}
        examples.append(
            dspy.Example(
                task_goal=request["goal"],
                expected_constraints_json=json.dumps(expected, ensure_ascii=False, sort_keys=True),
            ).with_inputs("task_goal")
        )
    if not examples:
        raise ValueError(f"Dataset {dataset_version} has no scored examples in {normalized_split}.")
    return examples


def dspy_constraint_extraction_metric(example: Any, prediction: Any, trace: Any = None) -> float:
    del trace
    try:
        expected = json.loads(example.expected_constraints_json)
        actual = json.loads(prediction.constraints_json)
    except (AttributeError, TypeError, json.JSONDecodeError):
        return 0.0
    return sum(actual.get(field) == expected.get(field) for field in EXTRACTION_FIELDS) / len(EXTRACTION_FIELDS)


def build_dspy_gepa_optimizer(*, max_metric_calls: int) -> Any:
    """Construct a serial, bounded GEPA optimizer; no compilation occurs here."""
    if max_metric_calls < 1:
        raise ValueError("max_metric_calls must be positive")
    try:
        import dspy  # type: ignore[import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to construct a GEPA optimizer.") from error
    return dspy.GEPA(
        metric=dspy_constraint_extraction_metric,
        max_full_evals=1,
        max_metric_calls=max_metric_calls,
        num_threads=1,
        use_merge=False,
        use_wandb=False,
        use_mlflow=False,
        seed=0,
    )


def build_budget_guarded_dspy_lm(
    *,
    model: str,
    api_key: str,
    api_base: str,
    max_model_calls: int,
    cost_budget_usd: Decimal,
    input_usd_per_million_tokens: Decimal,
    output_usd_per_million_tokens: Decimal,
    max_output_tokens: int,
    input_token_overhead: int = 512,
) -> Any:
    """Construct a fail-closed LM wrapper that reserves a conservative cost before each request."""
    if max_model_calls < 1 or input_token_overhead < 0:
        raise ValueError("Model call, output token, and input overhead limits must be valid positive limits.")
    if not MIN_REASONING_OUTPUT_TOKENS <= max_output_tokens <= MAX_MODEL_OUTPUT_TOKENS:
        raise ValueError(
            "The approved reasoning model requires an output limit between 16000 and 128000 tokens."
        )
    if not cost_budget_usd.is_finite() or cost_budget_usd <= 0:
        raise ValueError("A positive, explicitly authorized cost budget is required.")
    if not input_usd_per_million_tokens.is_finite() or input_usd_per_million_tokens <= 0:
        raise ValueError("A positive input token price is required.")
    if not output_usd_per_million_tokens.is_finite() or output_usd_per_million_tokens <= 0:
        raise ValueError("A positive output token price is required.")
    if not api_key.strip() or api_base.rstrip("/") != OFFICIAL_OPENAI_API_BASE:
        raise ValueError("An explicit API key and the official OpenAI API endpoint are required.")
    if model != APPROVED_DSPY_MODEL:
        raise ValueError(f"Only the reviewed model is allowed: {APPROVED_DSPY_MODEL}.")
    try:
        import dspy  # type: ignore[import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to configure a language model.") from error

    class BudgetGuardedLM(dspy.LM):
        def __init__(self) -> None:
            self._budget_lock = threading.Lock()
            self._max_model_calls = max_model_calls
            self._budget = cost_budget_usd
            self._input_price = input_usd_per_million_tokens
            self._output_price = output_usd_per_million_tokens
            self._max_output_tokens = max_output_tokens
            self._input_token_overhead = input_token_overhead
            self._model_calls = 0
            self._reserved_cost = Decimal("0")
            super().__init__(
                model=model,
                model_type="chat",
                api_key=api_key,
                api_base=api_base,
                temperature=0,
                max_tokens=max_output_tokens,
                num_retries=0,
                cache=False,
            )

        def __call__(
            self,
            prompt: Any = None,
            *,
            cache: bool | None = None,
            rollout_id: Any = None,
            **options: Any,
        ) -> Any:
            del cache  # The optional disk cache is disabled for these research calls.
            config = getattr(prompt, "config", {}) or {}
            if not isinstance(config, dict):
                config = getattr(config, "model_dump", lambda: {})() or {}
            requested_output_tokens = int(
                options.get("max_tokens") or config.get("max_tokens") or self._max_output_tokens
            )
            if requested_output_tokens > self._max_output_tokens:
                raise RuntimeError("DSPy output token request exceeds the configured hard limit.")
            serialized_prompt = json.dumps(
                {"prompt": prompt, "options": options}, ensure_ascii=False, default=str
            ).encode("utf-8")
            input_tokens_upper_bound = len(serialized_prompt) + self._input_token_overhead
            output_multiplier = max(1, int(options.get("n", config.get("n", 1))))
            reserved_cost = (
                Decimal(input_tokens_upper_bound) * self._input_price
                + Decimal(requested_output_tokens * output_multiplier) * self._output_price
            ) / Decimal(1_000_000)
            with self._budget_lock:
                if self._model_calls + 1 > self._max_model_calls:
                    raise RuntimeError("DSPy model-call budget exhausted before provider request.")
                if self._reserved_cost + reserved_cost > self._budget:
                    raise RuntimeError("DSPy cost budget exhausted before provider request.")
                self._model_calls += 1
                self._reserved_cost += reserved_cost
            return super().__call__(prompt, cache=False, rollout_id=rollout_id, **options)

        def budget_snapshot(self) -> dict[str, Any]:
            with self._budget_lock:
                return {
                    "model_call_count": self._model_calls,
                    "reserved_worst_case_cost_usd": str(self._reserved_cost),
                    "budget_cap_usd": str(self._budget),
                    "confirmed_billing_usd": "NOT_AVAILABLE_FROM_LOCAL_RESERVATION",
                }

    return BudgetGuardedLM()
