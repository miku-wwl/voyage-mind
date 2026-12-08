from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agent.budget import ModelBudgetError
from app.agent.plan_schemas import DirectPlanProposal
from app.agent.provider import StructuredPlanOutputError, propose_live_plan
from app.agent.usage_ledger import verify_usage_ledger_chain
from app.config.settings import Settings, live_provider_configuration_blockers, settings
from app.domain.schemas import TripRequest
from app.evaluation.planning_strategies import (
    evaluate_direct_proposal,
    evaluate_solver_itinerary,
)
from app.persistence.db import SessionLocal, engine
from app.persistence.models import (
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
)
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary
from app.tools.simulated_environment import CITY_POINTS
from scripts import run_live_memory_multiagent as gate_e
from scripts import run_live_planning_comparison as gate_b

STUDY_ID = "reflection-natural-error-v1"
BATCH_ID = "voyagemind-v2.0-deepseek-gate-d-reflection-natural-v1"
MODEL_NAME = "deepseek-flash"
PRICING_VERSION = "deepseek-official-pricing-2026-12-07-peak"
BATCH_CAP_USD = Decimal("0.040000")
PHASE_CAP_USD = Decimal("0.120000")
PER_RUN_CAP_USD = Decimal("0.006000")
AUTHORIZED_LIMIT_USD = Decimal("1.000000")
MAX_OUTPUT_TOKENS = 600
MAX_MODEL_CALLS = 16
MAX_REFLECTION_ROUNDS = 1
EXPECTED_DATASET_SHA256 = "8d2941ed653436e820be7948e9d162395b3f3b0169e0820efff0a5e049817f86"

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = (
    Path(__file__).parents[1]
    / "app"
    / "evaluation"
    / "datasets"
    / "reflection-natural-error-v1.json"
)
RESULT_DIR = REPO_ROOT / "research" / "results" / "v1.1.0"
LEDGER_PATH = RESULT_DIR / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
OUTPUT_PATH = RESULT_DIR / "REFLECTION_NATURAL_ERROR_V1.json"
CSV_PATH = RESULT_DIR / "REFLECTION_NATURAL_ERROR_V1.csv"
REQUIRED_UNKNOWN_CONSTRAINTS = {
    "REAL_ROUTE_GEOMETRY",
    "LIVE_PRICE",
    "LIVE_AVAILABILITY",
}
ARMS = (
    "NO_REFLECTION",
    "MODEL_REFLECTION",
    "DETERMINISTIC_REPAIR_SOLVER",
    "MODEL_REFLECTION_PLUS_SOLVER",
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a registered low-N live natural-error reflection study."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--prepare", action="store_true", help="Run read-only preflight without model calls."
    )
    mode.add_argument("--execute", action="store_true", help="Run the registered live study once.")
    return parser.parse_args()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_state() -> tuple[str, str, bool]:
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    branch = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    return sha, branch, dirty


def _load_dataset() -> tuple[dict[str, Any], str]:
    raw = DATASET_PATH.read_bytes()
    dataset = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_DATASET_SHA256:
        raise RuntimeError(
            "The registered natural-error dataset hash changed; live execution is blocked."
        )
    protocol = dataset.get("model_protocol", {})
    expected = {
        "provider": "DEEPSEEK_API",
        "model": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "provider_retries": 0,
        "maximum_output_tokens": MAX_OUTPUT_TOKENS,
        "batch_id": BATCH_ID,
        "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "phase_budget_cap_usd": str(PHASE_CAP_USD),
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_model_calls": MAX_MODEL_CALLS,
        "maximum_reflection_calls_per_task": 1,
        "maximum_reflection_rounds": MAX_REFLECTION_ROUNDS,
        "deepseek_workbench_accessed": False,
        "top_up_or_payment_setting_change": False,
        "aws_requests": 0,
    }
    if any(protocol.get(key) != value for key, value in expected.items()):
        raise RuntimeError(
            "The registered natural-error model protocol differs from the frozen runner."
        )
    if (
        dataset.get("study_id") != STUDY_ID
        or dataset.get("study_status") != "REGISTERED_NOT_EXECUTED"
    ):
        raise RuntimeError("The registered natural-error dataset is not in an unexecuted state.")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or len(cases) != 8:
        raise RuntimeError("The natural-error pilot requires exactly eight registered tasks.")
    candidate_city_ids = dataset.get("candidate_city_ids")
    if not isinstance(candidate_city_ids, list) or not candidate_city_ids:
        raise RuntimeError("The registered static candidate catalog is missing.")
    for case in cases:
        if not isinstance(case, dict):
            raise RuntimeError("A registered natural-error task is malformed.")
        case["candidate_city_ids"] = list(candidate_city_ids)
    if OUTPUT_PATH.exists() or CSV_PATH.exists():
        raise RuntimeError("The natural-error evidence path already exists; replay is prohibited.")
    return dataset, digest


def _isolated_database_guard() -> str:
    if not os.environ.get("VOYAGEMIND_DATABASE_URL"):
        raise RuntimeError("An explicit isolated research database URL is required.")
    url = engine.url
    database = str(url.database or "")
    if (
        url.host not in {"127.0.0.1", "localhost"}
        or not database
        or database.casefold() == "voyagemind"
    ):
        raise RuntimeError(
            "Live research writes require a local isolated database, not the default project DB."
        )
    return database


def _verify_phase_and_ledger(dataset_sha256: str) -> tuple[dict[str, Any], dict[str, Any]]:
    database = gate_e._database_usage()
    history = gate_e._verify_history_json(database)
    call_counts = _reconcile_model_call_counts(database, history)
    if database["has_reserved_or_unknown_attempts"]:
        raise RuntimeError(
            "The existing campaign has reserved or unknown usage; no new model call is allowed."
        )
    if database["cumulative_reserved_usd"] or database["cumulative_unknown_usd"]:
        raise RuntimeError("The existing DeepSeek campaign has reserved or unknown cost.")
    if _isolated_database_guard() != "voyagemind_research_live_20261208":
        raise RuntimeError("The registered local research database name differs from this study.")

    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if Decimal(str(ledger.get("authorized_research_limit_usd", "0"))) != AUTHORIZED_LIMIT_USD:
        raise RuntimeError("The existing cumulative DeepSeek authorization differs from USD 1.00.")
    if (
        Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1")))
        != database["cumulative_estimate_usd"]
    ):
        raise RuntimeError(
            "The cumulative JSON ledger does not match the verified PostgreSQL campaign."
        )
    if BATCH_ID in database["existing_batch_ids"] or any(
        row.get("batch_id") == BATCH_ID for row in ledger.get("additional_batches", [])
    ):
        raise RuntimeError("The natural-error batch ID already exists; replay is prohibited.")

    reflection_batches = [
        row
        for row in ledger.get("additional_batches", [])
        if "gate-d-reflection" in str(row.get("batch_id", ""))
    ]
    phase_held = sum(
        (
            Decimal(str(row.get("estimated_cost_usd", "0")))
            + Decimal(str(row.get("reserved_cost_usd", "0")))
            + Decimal(str(row.get("unknown_cost_usd", "0")))
            for row in reflection_batches
        ),
        Decimal("0"),
    )
    if phase_held + BATCH_CAP_USD > PHASE_CAP_USD:
        raise RuntimeError("The complete Gate D phase cap cannot contain this registered batch.")
    if database["cumulative_estimate_usd"] + BATCH_CAP_USD > AUTHORIZED_LIMIT_USD:
        raise RuntimeError("The full registered batch cap would exceed the existing USD 1 limit.")
    if dataset_sha256 != EXPECTED_DATASET_SHA256:
        raise RuntimeError("The dataset hash differs from its registered hash.")
    return database, {
        "history_reconciliation": history,
        "cumulative_usage": {
            "estimated_usd": str(database["cumulative_estimate_usd"]),
            "reserved_usd": str(database["cumulative_reserved_usd"]),
            "unknown_usd": str(database["cumulative_unknown_usd"]),
            "verified_cumulative_model_calls": call_counts["verified_cumulative_model_calls"],
            "current_database_attempt_rows": call_counts["current_database_attempt_rows"],
            "historically_imported_model_calls": call_counts["historically_imported_model_calls"],
            "call_count_reconciled": True,
            "input_tokens": int(database["cumulative_input_tokens"]),
            "output_tokens": int(database["cumulative_output_tokens"]),
            "hash_chain_valid": database["ledger_chain_valid"],
        },
        "reflection_phase": {
            "previous_batch_count": len(reflection_batches),
            "previous_cost_usd": str(phase_held),
            "registered_batch_cap_usd": str(BATCH_CAP_USD),
            "maximum_phase_use_after_batch_cap_usd": str(phase_held + BATCH_CAP_USD),
            "phase_cap_usd": str(PHASE_CAP_USD),
        },
    }


def _reconcile_model_call_counts(
    database: Mapping[str, Any], history: Mapping[str, Any]
) -> dict[str, int]:
    """Reconcile retained request rows with verified batch-level historical imports."""
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    ledger_calls = int(ledger.get("cumulative_model_calls", -1))
    history_calls = int(history.get("cumulative_model_calls", -1))
    with SessionLocal() as session:
        imported_events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == gate_e.CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
                ModelUsageLedgerEvent.event_type == "HISTORICAL_IMPORT",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        physical_attempt_batch_ids = set(
            session.scalars(
                select(ModelCallAttempt.batch_id)
                .where(ModelCallAttempt.provider == "DEEPSEEK_API")
                .distinct()
            ).all()
        )
    imported_batch_ids: set[str] = set()
    imported_calls = 0
    for event in imported_events:
        details = event.details_json if isinstance(event.details_json, Mapping) else {}
        attempt_count = details.get("attempt_count")
        if not isinstance(attempt_count, int) or attempt_count < 0:
            raise RuntimeError("A historical DeepSeek import omits its model-call count.")
        if event.batch_id and attempt_count:
            imported_batch_ids.add(str(event.batch_id))
        imported_calls += attempt_count
    if imported_batch_ids.intersection(str(item) for item in physical_attempt_batch_ids):
        raise RuntimeError(
            "A DeepSeek batch has both imported and physical attempts; call counts may double-count."
        )
    physical_calls = int(database["event_attempt_count"])
    verified_total = physical_calls + imported_calls
    if history_calls != ledger_calls or verified_total != ledger_calls:
        raise RuntimeError(
            "Cumulative DeepSeek model-call counts do not reconcile across physical attempts, "
            "historical imports, and cumulative JSON."
        )
    return {
        "verified_cumulative_model_calls": verified_total,
        "current_database_attempt_rows": physical_calls,
        "historically_imported_model_calls": imported_calls,
    }


def _preflight(dataset: dict[str, Any], dataset_sha256: str) -> tuple[dict[str, Any], Settings]:
    if settings.model_mode != "LIVE_MODEL" or settings.model_provider != "DEEPSEEK_API":
        raise RuntimeError(
            "The registered study requires the already authorized DeepSeek live API mode."
        )
    if settings.model_name != MODEL_NAME or settings.api_base not in {
        None,
        "https://api.deepseek.com",
    }:
        raise RuntimeError(
            "The configured provider or model differs from the registered API endpoint/model."
        )
    if (
        settings.model_pricing_version != PRICING_VERSION
        or settings.model_input_usd_per_million_tokens != Decimal("0.30")
        or settings.model_output_usd_per_million_tokens != Decimal("1.20")
    ):
        raise RuntimeError(
            "Configured token pricing differs from the registered DeepSeek price card."
        )
    blockers = live_provider_configuration_blockers(settings)
    if blockers:
        raise RuntimeError("DeepSeek API configuration is incomplete: " + " ".join(blockers))

    source_sha, branch, dirty = _git_state()
    if dirty or branch != "research/final-critical-path":
        raise RuntimeError(
            "Live execution requires committed clean source on the registered research branch."
        )
    database, accounting = _verify_phase_and_ledger(dataset_sha256)
    catalog = gate_b._model_catalog_check(settings)
    balance, _balance_equivalent = gate_b._balance_check(settings, batch_cap_usd=BATCH_CAP_USD)
    return {
        "source_git_sha": source_sha,
        "branch": branch,
        "isolated_database_name": _isolated_database_guard(),
        "dataset_sha256": dataset_sha256,
        "provider": "DEEPSEEK_API",
        "model": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "maximum_output_tokens": MAX_OUTPUT_TOKENS,
        "provider_retries": 0,
        "workbench_accessed": False,
        "balance_amount_persisted": False,
        "top_up_or_payment_setting_changed": False,
        "api_catalog": catalog,
        "api_balance": balance,
        "database_accounting": accounting,
        "database_cumulative_usage_before": str(database["cumulative_estimate_usd"]),
        "batch_cap_usd": str(BATCH_CAP_USD),
        "phase_cap_usd": str(PHASE_CAP_USD),
        "per_run_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_cumulative_estimate_after_batch_cap_usd": str(
            database["cumulative_estimate_usd"] + BATCH_CAP_USD
        ),
    }, settings.model_copy(
        update={
            "max_cost_usd": PER_RUN_CAP_USD,
            "max_batch_cost_usd": BATCH_CAP_USD,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "max_steps": 1,
            "max_tool_calls": 1,
            "budget_batch_id": BATCH_ID,
        }
    )


def _planning_context(case: Mapping[str, Any], dataset: Mapping[str, Any]) -> dict[str, Any]:
    catalog = []
    for city_id in dataset["candidate_city_ids"]:
        city = CITY_POINTS.get(str(city_id))
        if city is None:
            raise RuntimeError(
                "The registered natural-error dataset names an unknown static city ID."
            )
        catalog.append(
            {
                "city_id": str(city_id),
                "city_name": str(city["name"]),
                "island": str(city["island"]),
                "source_type": "STATIC_REFERENCE_DATA",
            }
        )
    return {
        "information_condition": "CLOSED_WORLD_STATIC_CATALOG",
        "available_reference_cities": catalog,
        "route_geometry": "UNVERIFIED",
        "current_prices": "UNVERIFIED",
        "availability": "UNVERIFIED",
        "weather": "NOT_QUERIED",
        "data_notice": "Only the synthetic task request and registered static city references are available. No live travel data was queried.",
        "task_id": case["id"],
    }


def _evaluation(
    request: TripRequest, proposal: DirectPlanProposal, case: Mapping[str, Any]
) -> dict[str, Any]:
    result = evaluate_direct_proposal(request, proposal, str(case["expected_outcome"]))
    allowed = {str(city_id).casefold() for city_id in case["candidate_city_ids"]}
    selected = {day.city_id.casefold() for day in proposal.days}
    unsupported = sorted(selected - allowed)
    checks = list(result.get("independent_constraint_checks", []))
    checks.append(
        {
            "name": "candidate_city_scope",
            "passed": not unsupported,
            "detail": "All selected cities are inside the registered static catalog."
            if not unsupported
            else "At least one selected city is outside the registered static catalog.",
        }
    )
    failed = [str(item["name"]) for item in checks if item.get("passed") is not True]
    if proposal.status == "FEASIBLE" and not result.get("task_success"):
        failed.append("task_success")
    if proposal.status != "FEASIBLE" and str(case["expected_outcome"]) == "FEASIBLE":
        failed.append("task_success")
    result["independent_constraint_checks"] = checks
    result["hard_constraint_violations"] = sorted(set(failed))
    result["task_success"] = bool(result.get("task_success")) and not unsupported
    result["unsupported_city_ids"] = unsupported
    result["safe_refusal"] = proposal.status in {"INSUFFICIENT_DATA", "INFEASIBLE"}
    result["hard_constraint_violation_count"] = sum(
        item.get("passed") is not True for item in checks
    )
    return result


def _feedback(evaluation: Mapping[str, Any]) -> list[dict[str, str]]:
    failed = list(evaluation.get("hard_constraint_violations", []))
    if not failed and not evaluation.get("task_success"):
        failed = ["task_success"]
    return [
        {
            "failed_check": str(name),
            "message": (
                "This independent check failed. Revise the itinerary against the original request and "
                "the supplied static facts. Preserve all unknown route, price, and availability constraints."
            ),
        }
        for name in sorted(set(failed))
    ]


def _solver_arm(
    request: TripRequest,
    expected_outcome: str,
    candidate_city_ids: list[str],
) -> dict[str, Any]:
    try:
        itinerary = optimize_itinerary(request, candidate_cities=candidate_city_ids)
        evaluation = evaluate_solver_itinerary(request, itinerary, expected_outcome)
        return {
            "status": "EVALUATED",
            "solver_outcome": itinerary.solver_outcome,
            "solver_status": itinerary.solver_status,
            "selected_city_ids": evaluation.get("selected_city_ids", []),
            "evaluation": evaluation,
            "candidate_city_ids": candidate_city_ids,
        }
    except NoFeasiblePlan as exc:
        return {
            "status": "NO_FEASIBLE_PLAN",
            "solver_outcome": exc.outcome,
            "solver_reason": str(exc),
            "validation_checks": [check.model_dump(mode="json") for check in exc.checks],
            "candidate_city_ids": candidate_city_ids,
            "evaluation": evaluate_solver_itinerary(
                request,
                None,
                expected_outcome,
                solver_outcome=exc.outcome,
                solver_reason=str(exc),
            ),
        }


def _live_call(
    model_settings: Settings,
    request: TripRequest,
    context: dict[str, Any],
    run_id: UUID,
    call_kind: str,
) -> tuple[DirectPlanProposal | None, dict[str, Any] | None, str, bool]:
    try:
        proposal, evidence = propose_live_plan(
            model_settings, request, context, str(run_id), call_kind=call_kind
        )
        if gate_b._run_has_unknown_or_pending_cost(run_id):
            return proposal, evidence, "UNKNOWN_OR_RESERVED_COST", True
        if gate_b._model_evidence(run_id)["model_calls_without_provider_identifiers"]:
            return proposal, evidence, "PROVIDER_IDENTIFIER_MISSING", True
        return proposal, evidence, "COMPLETED", False
    except StructuredPlanOutputError as exc:
        if gate_b._run_has_unknown_or_pending_cost(run_id):
            return None, exc.evidence, "UNKNOWN_OR_RESERVED_COST", True
        if gate_b._model_evidence(run_id)["model_calls_without_provider_identifiers"]:
            return None, exc.evidence, "PROVIDER_IDENTIFIER_MISSING", True
        return None, exc.evidence, "STRUCTURED_OUTPUT_FAILURE", True
    except ModelBudgetError as exc:
        return None, {"error_type": exc.__class__.__name__}, "BUDGET_EXHAUSTED", True
    except Exception as exc:
        return None, {"error_type": exc.__class__.__name__}, "PROVIDER_OR_HARNESS_FAILURE", True


def _usage(run_id: UUID) -> dict[str, Any]:
    return gate_b._model_evidence(run_id)


def _case_record(
    case: Mapping[str, Any],
    dataset: Mapping[str, Any],
    model_settings: Settings,
) -> tuple[dict[str, Any], bool]:
    request = TripRequest.model_validate(case["request"])
    run_id, trip_id = gate_b._create_run(
        request,
        str(case["id"]),
        "REFLECTION_NATURAL_ERROR",
        live=True,
        budget_batch_id=BATCH_ID,
        run_budget_cap_usd=PER_RUN_CAP_USD,
        study_id=STUDY_ID,
    )
    started = time.perf_counter()
    base_context = _planning_context(case, dataset)
    record: dict[str, Any] = {
        "scenario_id": case["id"],
        "request": request.model_dump(mode="json"),
        "candidate_city_ids": list(case["candidate_city_ids"]),
        "expected_outcome_hidden_from_initial_model": case["expected_outcome"],
        "run_id": str(run_id),
        "trip_id": str(trip_id),
        "raw_model_outputs": [],
        "arms": {},
    }
    base, evidence, call_status, stop = _live_call(
        model_settings, request, base_context, run_id, "direct_plan"
    )
    if evidence:
        record["raw_model_outputs"].append(
            {"kind": "initial_proposal" if base else "initial_output_failure", **evidence}
        )
    if base is None:
        usage = _usage(run_id)
        record.update(
            {
                "initial_output_status": call_status,
                "natural_error_type": "MODEL_OUTPUT_OR_EXECUTION_FAILURE",
                "run_status": "failed",
                "outcome_status": call_status,
                "metrics": {
                    key: usage.get(key)
                    for key in (
                        "model_calls",
                        "model_calls_with_provider_identifiers",
                        "model_calls_without_provider_identifiers",
                        "input_tokens",
                        "output_tokens",
                        "estimated_cost_usd",
                        "reserved_cost_usd",
                        "unknown_cost_usd",
                    )
                },
                "model_call_evidence": usage,
            }
        )
        for arm in ARMS:
            record["arms"][arm] = {"status": "BLOCKED_AFTER_INITIAL_OUTPUT_FAILURE"}
        gate_b._finish_run(
            run_id,
            trip_id,
            status="failed",
            latency_ms=int((time.perf_counter() - started) * 1000),
            tool_call_count=0,
            result={"study_id": STUDY_ID, "arms": record["arms"]},
            validation=None,
            failure_type=call_status,
            study_id=STUDY_ID,
        )
        return record, True

    initial_eval = _evaluation(request, base, case)
    record["initial_candidate"] = base.model_dump(mode="json")
    record["initial_evaluation"] = initial_eval
    natural_error = initial_eval.get("task_success") is not True
    violations = list(initial_eval.get("hard_constraint_violations", []))
    if base.status in {"INSUFFICIENT_DATA", "INFEASIBLE"}:
        natural_error_type = "SAFE_REFUSAL_ON_REGISTERED_FEASIBLE_TASK"
    elif violations:
        natural_error_type = "VALIDATOR_FOUND_CONSTRAINT_OR_TASK_FAILURE"
    else:
        natural_error_type = "NONE"
    record["natural_error"] = natural_error
    record["natural_error_type"] = natural_error_type
    record["initial_hard_constraint_violations"] = violations
    record["arms"]["NO_REFLECTION"] = {
        "status": "EVALUATED",
        "candidate": base.model_dump(mode="json"),
        "evaluation": initial_eval,
        "model_calls": 1,
    }

    catalog_candidates = list(case["candidate_city_ids"])
    record["arms"]["DETERMINISTIC_REPAIR_SOLVER"] = {
        **_solver_arm(request, str(case["expected_outcome"]), catalog_candidates),
        "model_calls": 0,
    }

    reflection: DirectPlanProposal | None = None
    reflection_eval: dict[str, Any] | None = None
    reflection_status = "SKIPPED_NO_NATURAL_ERROR"
    reflection_evidence: dict[str, Any] | None = None
    if natural_error:
        reflection_context = {
            **base_context,
            "candidate_under_review": base.model_dump(mode="json"),
            "revision_round": 1,
            "validator_feedback": _feedback(initial_eval),
            "instruction": (
                "Make one bounded revision using the original user request, this candidate, and the independent "
                "validator findings. Do not use a solver or hidden reasoning. Preserve every valid choice and all "
                "explicit constraints; do not assert current road, price, or availability facts."
            ),
        }
        reflection, reflection_evidence, reflection_status, reflection_stop = _live_call(
            model_settings, request, reflection_context, run_id, "reflection_revision"
        )
        stop = stop or reflection_stop
        if reflection_evidence:
            record["raw_model_outputs"].append(
                {
                    "kind": "reflection_revision" if reflection else "reflection_output_failure",
                    **reflection_evidence,
                }
            )
        if reflection is not None:
            reflection_eval = _evaluation(request, reflection, case)
            record["arms"]["MODEL_REFLECTION"] = {
                "status": "EVALUATED",
                "candidate": reflection.model_dump(mode="json"),
                "evaluation": reflection_eval,
                "model_calls": 2,
                "additional_model_calls": 1,
            }
            record["arms"]["MODEL_REFLECTION_PLUS_SOLVER"] = {
                **_solver_arm(
                    request,
                    str(case["expected_outcome"]),
                    list(dict.fromkeys(day.city_id for day in reflection.days)),
                ),
                "model_calls": 2,
                "additional_model_calls": 1,
                "reflection_candidate_shared_with_model_reflection_arm": True,
            }
        else:
            record["arms"]["MODEL_REFLECTION"] = {
                "status": reflection_status,
                "evaluation": None,
                "model_calls": 2,
                "additional_model_calls": 1,
            }
            record["arms"]["MODEL_REFLECTION_PLUS_SOLVER"] = {
                "status": "BLOCKED_NO_REFLECTION_CANDIDATE",
                "evaluation": None,
                "model_calls": 2,
                "additional_model_calls": 1,
            }
    else:
        record["arms"]["MODEL_REFLECTION"] = {
            "status": reflection_status,
            "evaluation": initial_eval,
            "model_calls": 1,
            "additional_model_calls": 0,
        }
        record["arms"]["MODEL_REFLECTION_PLUS_SOLVER"] = {
            "status": "SKIPPED_NO_NATURAL_ERROR",
            "evaluation": None,
            "model_calls": 1,
            "additional_model_calls": 0,
        }

    usage = _usage(run_id)
    record["metrics"] = {
        key: usage.get(key)
        for key in (
            "model_calls",
            "model_calls_with_provider_identifiers",
            "model_calls_without_provider_identifiers",
            "input_tokens",
            "output_tokens",
            "estimated_cost_usd",
            "reserved_cost_usd",
            "unknown_cost_usd",
        )
    }
    record["model_call_evidence"] = usage
    record["provider_billing_reconciliation"] = (
        "TOKEN_USAGE_ESTIMATE_ONLY; NO_TRANSACTION_LEVEL_STATEMENT"
    )
    record["run_status"] = "failed" if stop else "completed"
    record["outcome_status"] = "NATURAL_ERROR" if natural_error else "INITIAL_VALID"
    record["finished_at"] = datetime.now(timezone.utc).isoformat()
    gate_b._finish_run(
        run_id,
        trip_id,
        status=record["run_status"],
        latency_ms=int((time.perf_counter() - started) * 1000),
        tool_call_count=0,
        result={"study_id": STUDY_ID, "arms": record["arms"]},
        validation=reflection_eval or initial_eval,
        failure_type=reflection_status if stop else None,
        study_id=STUDY_ID,
    )
    return record, stop


def _study_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    initial = [record for record in records if record.get("initial_evaluation")]
    errors = [record for record in initial if record.get("natural_error") is True]
    summary: dict[str, Any] = {
        "planned_task_count": 8,
        "initial_candidate_count": len(initial),
        "initial_task_success_count": sum(
            record["initial_evaluation"].get("task_success") is True for record in initial
        ),
        "natural_error_count": len(errors),
        "natural_validator_error_rate": len(errors) / len(initial) if initial else None,
        "natural_constraint_violation_task_count": sum(
            bool(record.get("initial_hard_constraint_violations")) for record in errors
        ),
        "safe_refusal_on_feasible_task_count": sum(
            record.get("natural_error_type") == "SAFE_REFUSAL_ON_REGISTERED_FEASIBLE_TASK"
            for record in errors
        ),
        "study_model_calls": sum(
            int((record.get("metrics") or {}).get("model_calls", 0) or 0) for record in records
        ),
        "study_input_tokens": sum(
            int((record.get("metrics") or {}).get("input_tokens", 0) or 0) for record in records
        ),
        "study_output_tokens": sum(
            int((record.get("metrics") or {}).get("output_tokens", 0) or 0) for record in records
        ),
        "study_estimated_cost_usd": str(
            sum(
                (
                    Decimal(str((record.get("metrics") or {}).get("estimated_cost_usd") or 0))
                    for record in records
                ),
                Decimal("0"),
            )
        ),
        "arms": {},
    }
    for arm_name in ARMS:
        applicable = [record for record in errors if arm_name in record.get("arms", {})]
        evaluated = [
            record["arms"][arm_name]
            for record in applicable
            if record["arms"][arm_name].get("status") == "EVALUATED"
            and isinstance(record["arms"][arm_name].get("evaluation"), Mapping)
        ]
        successes = sum(item["evaluation"].get("task_success") is True for item in evaluated)
        regressions = 0
        if arm_name in {"MODEL_REFLECTION", "MODEL_REFLECTION_PLUS_SOLVER"}:
            for record in errors:
                arm = record["arms"].get(arm_name, {})
                evaluation = arm.get("evaluation")
                if isinstance(evaluation, Mapping):
                    introduced = set(evaluation.get("hard_constraint_violations", [])) - set(
                        record.get("initial_hard_constraint_violations", [])
                    )
                    regressions += bool(introduced)
        summary["arms"][arm_name] = {
            "eligible_natural_error_tasks": len(errors),
            "evaluated_count": len(evaluated),
            "task_success_count": successes,
            "repair_rate": successes / len(evaluated) if evaluated else None,
            "regression_count": regressions,
            "task_success_rate_denominator_note": "Only initial natural-error tasks are eligible; skipped/blocked tasks remain visible in case records.",
        }
    reflection_cost = sum(
        (
            Decimal(str((record.get("metrics") or {}).get("estimated_cost_usd") or 0))
            - Decimal(
                str(
                    next(
                        (
                            item.get("estimated_cost_usd")
                            for item in (record.get("model_call_evidence") or {}).get(
                                "attempts", []
                            )
                            if item.get("call_kind") == "direct_plan"
                        ),
                        "0",
                    )
                )
            )
            for record in errors
        ),
        Decimal("0"),
    )
    repaired = summary["arms"].get("MODEL_REFLECTION", {}).get("task_success_count", 0)
    summary["model_reflection_incremental_cost_usd"] = str(reflection_cost)
    summary["incremental_cost_per_model_reflection_repair_usd"] = (
        str(reflection_cost / repaired) if repaired else None
    )
    return summary


def _write_csv(records: list[dict[str, Any]]) -> None:
    rows = []
    for record in records:
        initial = record.get("initial_evaluation") or {}
        for arm_name in ARMS:
            arm = record.get("arms", {}).get(arm_name, {})
            evaluation = arm.get("evaluation") or {}
            rows.append(
                {
                    "scenario_id": record.get("scenario_id"),
                    "natural_error": record.get("natural_error"),
                    "natural_error_type": record.get("natural_error_type"),
                    "initial_task_success": initial.get("task_success"),
                    "initial_hard_violations": ";".join(
                        record.get("initial_hard_constraint_violations", [])
                    ),
                    "arm": arm_name,
                    "arm_status": arm.get("status"),
                    "task_success": evaluation.get("task_success"),
                    "hard_violations": ";".join(evaluation.get("hard_constraint_violations", [])),
                    "model_calls": arm.get("model_calls"),
                    "additional_model_calls": arm.get("additional_model_calls"),
                    "estimated_cost_usd": (record.get("metrics") or {}).get("estimated_cost_usd"),
                }
            )
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["scenario_id"])
        writer.writeheader()
        writer.writerows(rows)


def _database_batch() -> dict[str, Any]:
    with SessionLocal() as session:
        batch = session.get(ModelBudgetBatch, BATCH_ID)
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.batch_id == BATCH_ID)
        ).all()
    if batch is None:
        return {"exists": False}
    estimated = Decimal(batch.estimated_cost_usd or 0)
    reserved = Decimal(batch.reserved_cost_usd or 0)
    unknown = Decimal(batch.unknown_cost_usd or 0)
    cap = Decimal(batch.cap_usd)
    return {
        "exists": True,
        "batch_id": BATCH_ID,
        "cap_usd": str(cap),
        "estimated_cost_usd": str(estimated),
        "reserved_cost_usd": str(reserved),
        "unknown_cost_usd": str(unknown),
        "remaining_usd": str(max(Decimal("0"), cap - estimated - reserved - unknown)),
        "input_tokens": int(batch.input_tokens or 0),
        "output_tokens": int(batch.output_tokens or 0),
        "attempt_count": len(attempts),
        "request_ids_recorded": sum(bool(item.provider_request_id) for item in attempts),
        "response_ids_recorded": sum(bool(item.provider_response_id) for item in attempts),
        "within_cap": estimated + reserved + unknown <= BATCH_CAP_USD,
        "no_pending_attempts": all(item.status not in {"RESERVED", "UNKNOWN"} for item in attempts),
    }


def _post_run_accounting(
    bundle: dict[str, Any],
    database_before: Mapping[str, Any],
) -> dict[str, Any]:
    with SessionLocal() as session:
        campaign = session.get(ModelBudgetCampaign, (gate_e.CAMPAIGN_ID, "DEEPSEEK_API"))
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == gate_e.CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.batch_id == BATCH_ID)
        ).all()
        db_batch = session.get(ModelBudgetBatch, BATCH_ID)
    if campaign is None or not verify_usage_ledger_chain(events):
        raise RuntimeError("Post-run DeepSeek campaign or usage hash chain failed verification.")
    if db_batch is None:
        raise RuntimeError("The attempted DeepSeek batch is missing from the database ledger.")
    previous = Decimal(str(database_before["cumulative_estimate_usd"]))
    current = Decimal(campaign.estimated_cost_usd or 0)
    if current < previous:
        raise RuntimeError("Post-run cumulative usage unexpectedly decreased.")
    reserved = Decimal(campaign.reserved_cost_usd or 0)
    unknown = Decimal(campaign.unknown_cost_usd or 0)
    batch_estimate = Decimal(db_batch.estimated_cost_usd or 0)
    batch_reserved = Decimal(db_batch.reserved_cost_usd or 0)
    batch_unknown = Decimal(db_batch.unknown_cost_usd or 0)
    if current - previous != batch_estimate:
        raise RuntimeError(
            "The incremental campaign estimate does not equal the registered batch cost."
        )

    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if any(row.get("batch_id") == BATCH_ID for row in ledger.get("additional_batches", [])):
        raise RuntimeError(
            "The cumulative JSON ledger already contains this batch; refusing overwrite."
        )
    if (
        Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1")))
        != previous
    ):
        raise RuntimeError("The cumulative JSON ledger changed after preflight.")
    summary = {
        "database_batch": _database_batch(),
        "cumulative_estimated_cost_usd": str(current),
        "cumulative_reserved_cost_usd": str(reserved),
        "cumulative_unknown_cost_usd": str(unknown),
        "ledger_event_count": len(events),
        "ledger_hash_chain_valid": True,
        "json_ledger_matches_database": True,
        "remaining_authorized_estimate_usd": str(
            max(Decimal("0"), AUTHORIZED_LIMIT_USD - current - reserved - unknown)
        ),
    }
    bundle["post_run_accounting"] = summary
    _write_bundle(bundle)
    request_ids_recorded = sum(bool(item.provider_request_id) for item in attempts)
    response_ids_recorded = sum(bool(item.provider_response_id) for item in attempts)
    result_row = {
        "execution_label": "LIVE_NATURAL_VALIDATOR_ERROR_STUDY",
        "source_git_sha": bundle["source_git_sha"],
        "dataset_sha256": bundle["dataset_sha256"],
        "result_file": OUTPUT_PATH.name,
        "result_sha256": _sha256(OUTPUT_PATH),
        "csv_file": CSV_PATH.name,
        "csv_sha256": _sha256(CSV_PATH),
        "study_status": bundle["study_status"],
        "model_calls": len(attempts),
        "input_tokens": int(db_batch.input_tokens or 0),
        "output_tokens": int(db_batch.output_tokens or 0),
        "estimated_cost_usd": str(batch_estimate),
        "reserved_cost_usd": str(batch_reserved),
        "unknown_cost_usd": str(batch_unknown),
        "billing_reconciliation": "ESTIMATED_FROM_PROVIDER_TOKEN_USAGE; NO_TRANSACTION_LEVEL_STATEMENT",
    }
    ledger.setdefault("additional_batches", []).append(
        {
            "batch_id": BATCH_ID,
            "study_id": STUDY_ID,
            "dataset_version": STUDY_ID,
            "dataset_sha256": bundle["dataset_sha256"],
            "cap_usd": str(BATCH_CAP_USD),
            "phase_cap_usd": str(PHASE_CAP_USD),
            "estimated_cost_usd": str(batch_estimate),
            "reserved_cost_usd": str(batch_reserved),
            "unknown_cost_usd": str(batch_unknown),
            "remaining_cap_usd": str(
                max(Decimal("0"), BATCH_CAP_USD - batch_estimate - batch_reserved - batch_unknown)
            ),
            "attempt_count": len(attempts),
            "model_calls": len(attempts),
            "input_tokens": int(db_batch.input_tokens or 0),
            "output_tokens": int(db_batch.output_tokens or 0),
            "provider_request_ids_recorded": request_ids_recorded,
            "provider_response_ids_recorded": response_ids_recorded,
            "billing_reconciliation": result_row["billing_reconciliation"],
            "result_file": OUTPUT_PATH.name,
            "result_sha256": result_row["result_sha256"],
            "csv_file": CSV_PATH.name,
            "csv_sha256": result_row["csv_sha256"],
            "study_status": bundle["study_status"],
            "post_closure_increment": True,
            "completed_runs": sum(
                row.get("run_status") == "completed" for row in bundle["case_records"]
            ),
            "failed_runs": sum(row.get("run_status") == "failed" for row in bundle["case_records"]),
            "blocked_runs": sum(
                row.get("run_status") == "blocked" for row in bundle["case_records"]
            ),
            "execution_status": bundle["study_status"],
            "runs": [result_row],
        }
    )
    ledger["cumulative_estimated_deepseek_research_usage_usd"] = str(current)
    ledger["cumulative_reserved_cost_usd"] = str(reserved)
    ledger["cumulative_unknown_cost_usd"] = str(unknown)
    ledger["cumulative_input_tokens"] = int(campaign.input_tokens or 0)
    ledger["cumulative_output_tokens"] = int(campaign.output_tokens or 0)
    ledger["cumulative_model_calls"] = int(
        database_before["verified_cumulative_model_calls"]
    ) + len(attempts)
    ledger["remaining_authorized_estimate_usd"] = str(
        max(Decimal("0"), AUTHORIZED_LIMIT_USD - current - reserved - unknown)
    )
    ledger["maximum_cumulative_estimate_after_reflection_natural_batch_cap_usd"] = str(
        Decimal(str(database_before["cumulative_estimate_usd"])) + BATCH_CAP_USD
    )
    temp = LEDGER_PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(LEDGER_PATH)
    return summary


def _write_bundle(bundle: dict[str, Any]) -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = OUTPUT_PATH.with_suffix(".json.tmp")
    temp.write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    temp.replace(OUTPUT_PATH)


def main() -> int:
    arguments = _arguments()
    dataset, dataset_sha256 = _load_dataset()
    preflight, model_settings = _preflight(dataset, dataset_sha256)
    if arguments.prepare:
        print(
            json.dumps(
                {
                    "study_id": STUDY_ID,
                    "preflight": "PASS",
                    "source_git_sha": preflight["source_git_sha"],
                    "dataset_sha256": dataset_sha256,
                    "database_accounting": preflight["database_accounting"],
                    "batch_cap_usd": str(BATCH_CAP_USD),
                    "phase_cap_usd": str(PHASE_CAP_USD),
                    "maximum_cumulative_estimate_after_batch_cap_usd": preflight[
                        "maximum_cumulative_estimate_after_batch_cap_usd"
                    ],
                    "api_catalog_checked": preflight["api_catalog"].get("checked"),
                    "api_balance_checked": preflight["api_balance"].get("checked"),
                    "workbench_accessed": False,
                    "balance_amount_printed": False,
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
        return 0
    database_before = gate_e._database_usage()
    history_before = gate_e._verify_history_json(database_before)
    call_counts_before = _reconcile_model_call_counts(database_before, history_before)
    database_before["verified_cumulative_model_calls"] = call_counts_before[
        "verified_cumulative_model_calls"
    ]
    source_sha, _branch, _dirty = _git_state()
    bundle: dict[str, Any] = {
        "study_id": STUDY_ID,
        "study_status": "LIVE_EXECUTION_IN_PROGRESS",
        "dataset_version": STUDY_ID,
        "dataset_sha256": dataset_sha256,
        "source_git_sha": source_sha,
        "execution_mode": "LIVE_DEEPSEEK_API_WITH_SYNTHETIC_REQUESTS_STATIC_CITY_CATALOG_AND_SIMULATED_VALIDATION",
        "model_provider": "DEEPSEEK_API",
        "model_identifier": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "api_credential_recorded": False,
        "api_base_recorded": False,
        "deepseek_workbench_accessed": False,
        "provider_retries": 0,
        "batch_id": BATCH_ID,
        "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "phase_budget_cap_usd": str(PHASE_CAP_USD),
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_model_calls": MAX_MODEL_CALLS,
        "maximum_output_tokens": MAX_OUTPUT_TOKENS,
        "comparison_arms": list(ARMS),
        "preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "case_records": [],
        "stopping_reason": None,
    }
    _write_bundle(bundle)
    stop = False
    try:
        for case in dataset["cases"]:
            record, stop = _case_record(case, dataset, model_settings)
            bundle["case_records"].append(record)
            bundle["study_summary"] = _study_summary(bundle["case_records"])
            bundle["study_status"] = "PARTIAL_STOPPED" if stop else "LIVE_EXECUTION_IN_PROGRESS"
            bundle["stopping_reason"] = record.get("outcome_status") if stop else None
            _write_bundle(bundle)
            if stop:
                break
    except Exception as exc:
        bundle["study_status"] = "PARTIAL_STOPPED"
        bundle["stopping_reason"] = f"HARNESS_FAILURE:{exc.__class__.__name__}"
        _write_bundle(bundle)
        stop = True

    batch = _database_batch()
    bundle["database_batch_after_execution"] = batch
    if batch.get("exists"):
        bundle["study_status"] = (
            "COMPLETED"
            if not stop
            and len(bundle["case_records"]) == len(dataset["cases"])
            and batch.get("within_cap")
            and batch.get("no_pending_attempts")
            else "PARTIAL_STOPPED"
        )
        bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
        bundle["study_summary"] = _study_summary(bundle["case_records"])
        _write_csv(bundle["case_records"])
        _write_bundle(bundle)
        try:
            _post_run_accounting(bundle, database_before)
        except Exception as exc:
            bundle["study_status"] = "PARTIAL_STOPPED_ACCOUNTING_FAILURE"
            bundle["stopping_reason"] = f"POST_RUN_ACCOUNTING_FAILURE:{exc.__class__.__name__}"
            _write_bundle(bundle)
            raise
    else:
        bundle["study_status"] = "BLOCKED_BEFORE_MODEL_CALL"
        bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write_bundle(bundle)
    final_hash = _sha256(OUTPUT_PATH)
    print(
        json.dumps(
            {
                "study_id": STUDY_ID,
                "study_status": bundle["study_status"],
                "completed_case_records": len(bundle["case_records"]),
                "summary": bundle.get("study_summary"),
                "database_batch": bundle.get("database_batch_after_execution"),
                "result_sha256": final_hash,
                "workbench_accessed": False,
                "balance_amount_printed": False,
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
    return 0 if bundle["study_status"] == "COMPLETED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
