from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from app.agent.budget import (
    conservative_input_token_estimate,
    mark_model_call_unknown,
    record_model_response_evidence,
    reserve_model_call,
    settle_model_call,
)
from app.config.settings import LIVE_MODEL_PROVIDERS, Settings
from app.evaluation.datasets import dataset_sha256, load_dataset

REQUIRED_SPLITS = {"TRAIN", "DEVELOPMENT", "VALIDATION", "HELD_OUT_TEST"}
OFFICIAL_OPENAI_API_BASE = "https://api.openai.com/v1"
APPROVED_DSPY_MODEL = "openai/gpt-5.4-mini-2026-03-17"
MIN_REASONING_OUTPUT_TOKENS = 16_000
MAX_MODEL_OUTPUT_TOKENS = 128_000
DSPY_TARGET_LABEL_PROTOCOL = "explicit-text-constraints-v1"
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


def explicit_constraint_targets(scenario: Mapping[str, Any]) -> dict[str, Any]:
    """Derive canonical targets only for constraints visible in the user's goal text."""
    request = scenario.get("request")
    if not isinstance(request, Mapping):
        raise ValueError("Research scenario request must be an object.")
    goal = request.get("goal")
    if not isinstance(goal, str):
        raise ValueError("Research scenario goal must be text.")

    targets: dict[str, Any] = {}
    date_values = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", goal)
    if len(date_values) >= 2:
        targets["start_date"], targets["end_date"] = date_values[:2]
    elif len(date_values) == 1 and re.search(r"\bstart date\b", goal, re.IGNORECASE):
        targets["start_date"] = date_values[0]

    origin = request.get("origin")
    destination = request.get("destination")
    direct_route = False
    if isinstance(origin, str) and isinstance(destination, str):
        direct_route = re.search(
            rf"{re.escape(origin)}\s+to\s+{re.escape(destination)}",
            goal,
            re.IGNORECASE,
        ) is not None
        if direct_route:
            targets["origin"] = origin
            targets["destination"] = destination
    if not direct_route and isinstance(destination, str):
        if re.search(rf"\bto\s+{re.escape(destination)}\b", goal, re.IGNORECASE):
            targets["destination"] = destination

    travellers_match = re.search(
        r"\b(\d+)\s+travell?ers?\b", goal, re.IGNORECASE
    )
    if travellers_match:
        targets["travellers"] = int(travellers_match.group(1))

    currency = request.get("currency")
    if isinstance(currency, str):
        budget_match = re.search(
            rf"\b{re.escape(currency)}\s*([\d,]+(?:\.\d{{1,2}})?)\b",
            goal,
            re.IGNORECASE,
        )
        if budget_match:
            try:
                targets["budget_total_minor"] = int(
                    (Decimal(budget_match.group(1).replace(",", "")) * 100).quantize(Decimal("1"))
                )
            except InvalidOperation as error:
                raise ValueError("Explicit budget label is not a valid decimal amount.") from error

    transportation = request.get("transportation")
    transportation_patterns = {
        "driving": r"\bdriving plan\b|\btravel by car\b",
        "public_transit": r"\bpublic transit\b|\bpublic transport\b",
        "flight": r"\bflight\b|\bflying\b",
        "mixed": r"\bmixed transport\b|\bmixed modes\b",
    }
    if isinstance(transportation, str):
        mode_pattern = transportation_patterns.get(transportation)
        if mode_pattern and re.search(mode_pattern, goal, re.IGNORECASE):
            targets["transportation"] = transportation

    daily_driving_match = re.search(
        r"\b(\d+)\s+driving minutes per day\b", goal, re.IGNORECASE
    )
    if daily_driving_match:
        targets["max_daily_driving_minutes"] = int(daily_driving_match.group(1))

    walking_match = re.search(
        r"\b(?:walking|walk)[^.!?]{0,100}?\b(\d+(?:\.\d+)?)\s*km\b",
        goal,
        re.IGNORECASE,
    )
    if walking_match:
        targets["max_walking_distance_km"] = float(walking_match.group(1))

    must_visit = request.get("must_visit")
    if isinstance(must_visit, list):
        explicit_required_stops = re.search(
            r"\brequired stops?\s*:\s*([^.!?]+)", goal, re.IGNORECASE
        )
        explicitly_conflicting_visits = re.search(
            r"\bvisit\b[^.!?]+\bbut also exclude\b", goal, re.IGNORECASE
        )
        if explicit_required_stops or explicitly_conflicting_visits:
            targets["must_visit"] = [
                place
                for place in must_visit
                if isinstance(place, str)
                and (explicit_required_stops and place.casefold() in explicit_required_stops.group(1).casefold()
                     or explicitly_conflicting_visits and re.search(
                         rf"\bvisit\s+{re.escape(place)}\b", goal, re.IGNORECASE
                     ))
            ]

    excluded_places = request.get("excluded_places")
    if isinstance(excluded_places, list):
        explicit_exclusions = re.search(r"\bexclude\b[^.!?]*", goal, re.IGNORECASE)
        if explicit_exclusions:
            targets["excluded_places"] = [
                place
                for place in excluded_places
                if isinstance(place, str)
                and re.search(rf"\bexclude\s+{re.escape(place)}\b", goal, re.IGNORECASE)
            ]

    preferences = request.get("confirmed_preferences")
    if isinstance(preferences, list):
        explicit_preference = re.search(
            r"\bconfirmed preferred destination\b[^.!?]*", goal, re.IGNORECASE
        )
        if explicit_preference:
            targets["confirmed_preferences"] = [
                place
                for place in preferences
                if isinstance(place, str)
                and place.casefold() in explicit_preference.group(0).casefold()
            ]

    explicit_requirements = (
        r"do not assume a venue is open before\s+\d{1,2}:\d{2}",
        r"with a stated\s+\d+(?:\.\d+)?-hour duration for each activity",
        r"do not infer transport schedules from missing data",
    )
    for pattern in explicit_requirements:
        requirement_match = re.search(pattern, goal, re.IGNORECASE)
        if requirement_match:
            targets["additional_requirements"] = requirement_match.group(0)
            break

    return targets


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
        "target_label_protocol": DSPY_TARGET_LABEL_PROTOCOL,
        "dataset_license": dataset["license"],
        "source_git_sha": os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA", "WORKTREE_NOT_COMMITTED"),
        "optimizer": {
            "name": "DSPy GEPA",
            "version": "3.5.0",
            "max_metric_calls_for_bounded_pilot": 8,
            "development_valset_size": 3,
            "compile_arguments": {
                "trainset_split": "TRAIN",
                "valset_split": "DEVELOPMENT_FIXED_PILOT_SUBSET",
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
            "This zero-call plan does not compile a DSPy module; use the separately registered two-stage live runner for execution.",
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
        """Extract only travel constraints directly stated in the task; omit absent fields."""

        task_goal: str = dspy.InputField(desc="User-authored natural-language travel request")
        constraints_json: str = dspy.OutputField(
            desc=(
                "JSON object containing only explicitly stated VoyageMind constraint fields. "
                "Normalize scalar types, preserve the user's explicit values even if they require "
                "later validation, and omit unstated fields."
            )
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
        expected = explicit_constraint_targets(scenario)
        examples.append(
            dspy.Example(
                scenario_id=scenario["id"],
                task_goal=request["goal"],
                expected_constraints_json=json.dumps(expected, ensure_ascii=False, sort_keys=True),
            ).with_inputs("task_goal")
        )
    if not examples:
        raise ValueError(f"Dataset {dataset_version} has no scored examples in {normalized_split}.")
    return examples


def dspy_constraint_extraction_metric(
    example: Any,
    prediction: Any,
    trace: Any = None,
    pred_name: str | None = None,
    pred_trace: Any = None,
) -> float:
    """Score exact field recovery and accept DSPy's five-argument GEPA metric contract."""
    del trace, pred_name, pred_trace
    try:
        expected = json.loads(example.expected_constraints_json)
        actual = json.loads(prediction.constraints_json)
    except (AttributeError, TypeError, json.JSONDecodeError):
        return 0.0
    return sum(actual.get(field) == expected.get(field) for field in EXTRACTION_FIELDS) / len(EXTRACTION_FIELDS)


def build_dspy_gepa_optimizer(*, max_metric_calls: int, reflection_lm: Any) -> Any:
    """Construct a serial, bounded GEPA optimizer; no compilation occurs here."""
    if max_metric_calls < 1:
        raise ValueError("max_metric_calls must be positive")
    if reflection_lm is None:
        raise ValueError("GEPA requires a budget-guarded reflection language model.")
    try:
        import dspy  # type: ignore[import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to construct a GEPA optimizer.") from error
    return dspy.GEPA(
        metric=dspy_constraint_extraction_metric,
        max_metric_calls=max_metric_calls,
        reflection_lm=reflection_lm,
        reflection_minibatch_size=3,
        num_threads=1,
        use_merge=False,
        use_wandb=False,
        use_mlflow=False,
        seed=0,
    )


def _dspy_provider_configuration(settings: Settings) -> tuple[str, str, str]:
    """Map supported VoyageMind provider settings to DSPy's OpenAI-compatible client."""
    if settings.model_provider not in LIVE_MODEL_PROVIDERS:
        raise ValueError("DSPy research requires a configured live provider.")
    if settings.model_provider == "DEEPSEEK_API":
        api_base = settings.api_base or "https://api.deepseek.com"
        if api_base.rstrip("/") != "https://api.deepseek.com" or not settings.deepseek_api_key:
            raise ValueError("DSPy DeepSeek mode requires the official API endpoint and configured API key.")
        return f"openai/{settings.model_name}", settings.deepseek_api_key.get_secret_value(), api_base
    if settings.model_provider == "OPENAI_COMPATIBLE":
        if not settings.api_base or not settings.api_key:
            raise ValueError("DSPy OpenAI-compatible mode requires its configured endpoint and API key.")
        return f"openai/{settings.model_name}", settings.api_key.get_secret_value(), settings.api_base
    if settings.model_provider == "LOCAL_MODEL":
        if not settings.api_base:
            raise ValueError("DSPy local-model mode requires a configured OpenAI-compatible endpoint.")
        api_key = settings.api_key.get_secret_value() if settings.api_key else "local-model-no-auth"
        return f"openai/{settings.model_name}", api_key, settings.api_base
    raise ValueError(
        "DSPy currently supports DeepSeek, OpenAI-compatible, and local OpenAI-compatible endpoints."
    )


def _dspy_usage_pair(usage: Any) -> tuple[int, int] | None:
    if hasattr(usage, "model_dump"):
        usage = usage.model_dump()
    if not isinstance(usage, Mapping):
        return None
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    if (
        isinstance(input_tokens, bool)
        or not isinstance(input_tokens, int)
        or isinstance(output_tokens, bool)
        or not isinstance(output_tokens, int)
        or input_tokens < 0
        or output_tokens < 0
    ):
        return None
    return input_tokens, output_tokens


def _provider_identifier(value: Any, names: tuple[str, ...]) -> str | None:
    if isinstance(value, Mapping):
        for name in names:
            candidate = value.get(name)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()[:200]
        return None
    for name in names:
        candidate = getattr(value, name, None)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()[:200]
    return None


def _dspy_provider_identifiers(history_entry: Mapping[str, Any]) -> tuple[str | None, str | None]:
    response = history_entry.get("response")
    if isinstance(response, list):
        response = response[0] if response else None
    request = history_entry.get("request")
    request_id = _provider_identifier(request, ("_request_id", "request_id"))
    if request_id is None:
        request_id = _provider_identifier(response, ("_request_id", "request_id"))
    response_id = _provider_identifier(response, ("response_id", "id"))
    return request_id, response_id


def build_budget_guarded_dspy_lm(
    *,
    run_id: str,
    settings: Settings,
    max_model_calls: int,
    call_kind: str = "dspy_optimization",
) -> Any:
    """Build a DSPy LM whose every request uses VoyageMind's durable project ledger."""
    if max_model_calls < 1:
        raise ValueError("max_model_calls must be positive.")
    if not run_id.strip():
        raise ValueError("A persisted VoyageMind AgentRun ID is required for DSPy accounting.")
    if not call_kind or len(call_kind) > 80:
        raise ValueError("call_kind must contain 1 to 80 characters.")
    if settings.max_output_tokens < 1 or settings.max_output_tokens > MAX_MODEL_OUTPUT_TOKENS:
        raise ValueError("The configured maximum output token count is outside the supported hard limit.")
    model, api_key, api_base = _dspy_provider_configuration(settings)
    if (
        settings.model_input_usd_per_million_tokens is None
        or settings.model_output_usd_per_million_tokens is None
        or not settings.model_pricing_version
    ):
        raise ValueError("A versioned provider price card is required by the campaign ledger.")
    try:
        import dspy  # type: ignore[import-not-found, import-untyped]
    except ImportError as error:  # pragma: no cover - optional research dependency
        raise RuntimeError("Install the optional DSPy extra to configure a language model.") from error

    class BudgetGuardedLM(dspy.LM):
        def __init__(self) -> None:
            self._budget_lock = threading.Lock()
            self._provider_call_lock = threading.Lock()
            self._max_model_calls = max_model_calls
            self._model_calls = 0
            self._budget_exhaustions = 0
            self._attempt_ids: list[str] = []
            provider_options: dict[str, Any] = {}
            if settings.model_provider == "DEEPSEEK_API":
                # DSPy routes this OpenAI-compatible endpoint through its
                # canonical OpenAI Chat adapter, which accepts the official
                # DeepSeek reasoning-effort spelling, not provider-only
                # `thinking` payloads. `none` disables thinking on DeepSeek.
                provider_options["reasoning_effort"] = "none"
            super().__init__(
                model=model,
                model_type="chat",
                api_key=api_key,
                api_base=api_base,
                temperature=0,
                max_tokens=settings.max_output_tokens,
                num_retries=0,
                cache=False,
                **provider_options,
            )

        def __call__(
            self,
            prompt: Any = None,
            *,
            cache: bool | None = None,
            rollout_id: Any = None,
            **options: Any,
        ) -> Any:
            del cache  # The optional response cache is disabled for all research calls.
            config = getattr(prompt, "config", {}) or {}
            if not isinstance(config, Mapping):
                config = getattr(config, "model_dump", lambda: {})() or {}
            requested_output_tokens = options.get("max_tokens")
            if requested_output_tokens is None:
                requested_output_tokens = config.get("max_tokens", settings.max_output_tokens)
            if isinstance(requested_output_tokens, bool) or not isinstance(requested_output_tokens, int):
                raise RuntimeError("DSPy output token limit must be an integer.")
            if not 1 <= requested_output_tokens <= settings.max_output_tokens:
                raise RuntimeError("DSPy output token request exceeds the configured hard limit.")
            serialized_prompt = json.dumps(
                {"prompt": prompt, "options": options},
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )
            with self._budget_lock:
                if self._model_calls + 1 > self._max_model_calls:
                    self._budget_exhaustions += 1
                    raise RuntimeError("DSPy model-call budget exhausted before provider request.")
                next_call_number = self._model_calls + 1
                operation_key = hashlib.sha256(
                    f"{run_id}:{call_kind}:{next_call_number}:{serialized_prompt}".encode("utf-8")
                ).hexdigest()
                try:
                    attempt_id = reserve_model_call(
                        run_id=run_id,
                        settings=settings,
                        call_kind=call_kind,
                        input_token_estimate=conservative_input_token_estimate(
                            {
                                "prompt": prompt,
                                "options": options,
                                "output_token_limit": settings.max_output_tokens,
                            }
                        ),
                        operation_key=operation_key,
                        experiment_id=settings.budget_batch_id,
                    )
                except Exception:
                    self._budget_exhaustions += 1
                    raise
                self._model_calls = next_call_number
                self._attempt_ids.append(str(attempt_id))
            with self._provider_call_lock:
                try:
                    response = super().__call__(prompt, cache=False, rollout_id=rollout_id, **options)
                except Exception:
                    mark_model_call_unknown(attempt_id, "DSPyProviderCallFailure")
                    raise RuntimeError(
                        "DSPy provider call failed; the full conservative reservation remains unknown."
                    ) from None

                history = getattr(self, "history", [])
                latest = history[-1] if history and isinstance(history[-1], Mapping) else {}
                usage = _dspy_usage_pair(latest.get("usage"))
                provider_request_id, provider_response_id = _dspy_provider_identifiers(latest)
                try:
                    evidence = {
                        "attempt_id": str(attempt_id),
                        "provider_request_id": provider_request_id,
                        "provider_response_id": provider_response_id,
                        "usage_status": "AVAILABLE" if usage is not None else "MISSING",
                        "input_tokens": usage[0] if usage else None,
                        "output_tokens": usage[1] if usage else None,
                        "response_sha256": hashlib.sha256(
                            json.dumps(
                                response, ensure_ascii=False, sort_keys=True, default=str
                            ).encode("utf-8")
                        ).hexdigest(),
                    }
                    _stored, evidence_sha256 = record_model_response_evidence(
                        attempt_id,
                        evidence,
                        provider_request_id=provider_request_id,
                        provider_response_id=provider_response_id,
                    )
                except Exception:
                    mark_model_call_unknown(
                        attempt_id,
                        "DSPyEvidencePersistenceFailure",
                        provider_request_id=provider_request_id,
                        provider_response_id=provider_response_id,
                    )
                    raise RuntimeError(
                        "DSPy response evidence could not be persisted; the full reservation remains unknown."
                    ) from None
                if usage is None:
                    mark_model_call_unknown(
                        attempt_id,
                        "DSPyProviderUsageUnavailable",
                        provider_request_id=provider_request_id,
                        provider_response_id=provider_response_id,
                        response_evidence_sha256=evidence_sha256,
                    )
                else:
                    settle_model_call(
                        attempt_id,
                        usage,
                        response_evidence_sha256=evidence_sha256,
                        provider_request_id=provider_request_id,
                        provider_response_id=provider_response_id,
                    )
                return response

        def budget_snapshot(self) -> dict[str, Any]:
            with self._budget_lock:
                return {
                    "model_call_count": self._model_calls,
                    "max_model_calls": self._max_model_calls,
                    "budget_exhaustion_count": self._budget_exhaustions,
                    "attempt_ids": list(self._attempt_ids),
                    "accounting": "VOYAGEMIND_PROJECT_CAMPAIGN_LEDGER",
                    "confirmed_provider_billing_usd": "NOT_AVAILABLE_FROM_LOCAL_LEDGER",
                }

    return BudgetGuardedLM()
