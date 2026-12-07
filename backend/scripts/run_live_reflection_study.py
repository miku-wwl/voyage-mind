from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import time
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select

from app.agent.budget import ModelBudgetError
from app.agent.plan_schemas import DirectPlanProposal
from app.agent.provider import StructuredPlanOutputError, propose_live_plan
from app.config.settings import Settings, live_provider_configuration_blockers, settings
from app.domain.schemas import TripRequest
from app.evaluation.planning_strategies import evaluate_direct_proposal
from app.persistence.db import SessionLocal
from app.persistence.models import ModelBudgetBatch, ModelCallAttempt
from app.tools.simulated_environment import CITY_POINTS
from scripts import run_live_planning_comparison as gate_b

STUDY_ID = "reflection-repair-v1"
PROMPT_VERSION = "voyagemind-gate-d-seeded-repair-json-v1"
MODEL_NAME = "deepseek-flash"
PRICING_VERSION = "deepseek-official-pricing-2026-12-07-peak"
BATCH_ID = "voyagemind-v2.0-deepseek-gate-d-reflection-v1"
BATCH_CAP_USD = Decimal("0.080000")
PHASE_CAP_USD = Decimal("0.120000")
PER_RUN_CAP_USD = Decimal("0.020000")
MAX_OUTPUT_TOKENS = 900
MAX_REFLECTION_ROUNDS = 2
AUTHORIZED_LIMIT_USD = Decimal("1.000000")
EXPECTED_DATASET_SHA256 = "d48ccdfb8aa745f7a2e9230e08364c0c8e2b88edaccbbf9311db72065334f728"
PRIOR_CUMULATIVE_ESTIMATE_USD = Decimal("0.195845")
EXPECTED_DB_ESTIMATE_USD = Decimal("0.161218")
EXPECTED_DB_ATTEMPTS = {
    "voyagemind-v2.0-deepseek-gate-a": 20,
    "voyagemind-v2.0-deepseek-gate-b": 64,
    "voyagemind-v2.0-deepseek-gate-c": 30,
    "voyagemind-v2.0-deepseek-gate-c-v2": 30,
}
EXPECTED_DB_CAPS = {
    "voyagemind-v2.0-deepseek-gate-a": Decimal("0.250000"),
    "voyagemind-v2.0-deepseek-gate-b": Decimal("0.250000"),
    "voyagemind-v2.0-deepseek-gate-c": Decimal("0.180000"),
    "voyagemind-v2.0-deepseek-gate-c-v2": Decimal("0.140000"),
}
REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / f"{STUDY_ID}.json"
RESULT_DIR = REPO_ROOT / "research" / "results" / "v1.1.0"
LEDGER_PATH = RESULT_DIR / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
OUTPUT_PATH = RESULT_DIR / "REFLECTION_DEEPSEEK_V1.json"
BALANCE_ENDPOINT = "https://api.deepseek.com/user/balance"
ARMS = ("NO_REFLECTION", "ONE_REFLECTION_ROUND", "BOUNDED_MULTIPLE_REFLECTION_ROUNDS")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the preregistered Gate D reflection pilot.")
    parser.add_argument("--mode", choices=("live",), required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    return parser.parse_args()


def _git_state() -> tuple[str, bool]:
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT, check=True, capture_output=True, text=True).stdout.strip())
    return sha, dirty


def _load_dataset() -> tuple[dict[str, Any], str]:
    raw = DATASET_PATH.read_bytes()
    dataset = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_DATASET_SHA256:
        raise RuntimeError("The registered Gate D dataset hash changed; live execution is blocked.")
    if dataset.get("dataset_version") != STUDY_ID or dataset.get("study_status") != "REGISTERED_NOT_EXECUTED":
        raise RuntimeError("Gate D dataset is not in its preregistered, unexecuted state.")
    protocol = dataset.get("model_protocol", {})
    expected = {
        "provider": "DEEPSEEK_API", "model": MODEL_NAME, "pricing_version": PRICING_VERSION,
        "provider_retries": 0, "max_output_tokens": MAX_OUTPUT_TOKENS,
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD), "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "phase_budget_cap_usd": str(PHASE_CAP_USD), "max_reflection_rounds": MAX_REFLECTION_ROUNDS,
        "batch_id": BATCH_ID,
    }
    if any(protocol.get(key) != value for key, value in expected.items()):
        raise RuntimeError("Gate D dataset limits differ from the committed runner.")
    if not isinstance(dataset.get("cases"), list) or len(dataset["cases"]) != 4:
        raise RuntimeError("Gate D requires exactly four registered synthetic repair tasks.")
    return dataset, digest


def _verify_prior_artifacts() -> tuple[dict[str, Any], dict[str, Any]]:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if ledger.get("provider") != "DEEPSEEK_API" or ledger.get("model") != MODEL_NAME:
        raise RuntimeError("The cumulative ledger provider/model does not match Gate D.")
    if Decimal(str(ledger.get("authorized_research_limit_usd", "0"))) != AUTHORIZED_LIMIT_USD:
        raise RuntimeError("The existing DeepSeek research limit differs from USD 1.")
    if Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1"))) != PRIOR_CUMULATIVE_ESTIMATE_USD:
        raise RuntimeError("The cumulative DeepSeek estimate differs from the frozen Gate D baseline.")
    if Decimal(str(ledger.get("cumulative_reserved_cost_usd", "0"))) or Decimal(str(ledger.get("cumulative_unknown_cost_usd", "0"))):
        raise RuntimeError("The prior cumulative ledger contains reserved or unknown usage.")
    campaign, batches, gate_a_runs = ledger.get("campaign"), ledger.get("additional_batches"), ledger.get("runs")
    if not isinstance(campaign, Mapping) or not isinstance(batches, list) or not isinstance(gate_a_runs, list):
        raise RuntimeError("The cumulative DeepSeek ledger structure is incomplete.")

    def verify(row: Mapping[str, Any]) -> Decimal:
        name, expected_hash = row.get("result_file"), row.get("result_sha256")
        if not isinstance(name, str) or not isinstance(expected_hash, str):
            raise RuntimeError("A prior result ledger row omits its file or hash.")
        path = (RESULT_DIR / name).resolve()
        if path.parent != RESULT_DIR.resolve() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise RuntimeError("A prior result is missing, outside the evidence directory, or hash-mismatched.")
        artifact = json.loads(path.read_text(encoding="utf-8"))
        estimated = Decimal(str(row.get("estimated_cost_usd", artifact.get("estimated_cost_usd", "-1"))))
        if Decimal(str(row.get("reserved_cost_usd", artifact.get("reserved_cost_usd", "0")) or 0)) or Decimal(str(row.get("unknown_cost_usd", artifact.get("unknown_cost_usd", "0")) or 0)):
            raise RuntimeError("A prior DeepSeek artifact has reserved or unknown usage.")
        csv_name, csv_hash = row.get("csv_file"), row.get("csv_sha256")
        if csv_name and csv_hash:
            csv_path = (RESULT_DIR / str(csv_name)).resolve()
            if csv_path.parent != RESULT_DIR.resolve() or not csv_path.is_file() or hashlib.sha256(csv_path.read_bytes()).hexdigest() != csv_hash:
                raise RuntimeError("A prior result CSV is missing or hash-mismatched.")
        return estimated

    gate_a_total = sum((verify(row) for row in gate_a_runs), Decimal("0"))
    if gate_a_total != Decimal(str(campaign.get("estimated_cost_usd", "-1"))):
        raise RuntimeError("Hash-verified Gate A artifacts do not match the ledger summary.")
    other_total = Decimal("0")
    studies: set[str] = set()
    for batch in batches:
        study_id = str(batch.get("study_id", ""))
        if study_id not in {"planning-strategy-pilot-v1", "react-vs-plan-execute"} or study_id in studies:
            raise RuntimeError("The ledger contains a missing, duplicate, or unregistered study batch.")
        studies.add(study_id)
        if Decimal(str(batch.get("reserved_cost_usd", "0"))) or Decimal(str(batch.get("unknown_cost_usd", "0"))):
            raise RuntimeError("A prior DeepSeek batch has reserved or unknown cost.")
        rows = batch.get("runs")
        if not isinstance(rows, list):
            raise RuntimeError("A prior DeepSeek batch omits its raw result rows.")
        amount = sum((verify(row) for row in rows), Decimal("0"))
        if amount != Decimal(str(batch.get("estimated_cost_usd", "-1"))):
            raise RuntimeError("Hash-verified prior results do not sum to their batch estimate.")
        other_total += amount
    if studies != {"planning-strategy-pilot-v1", "react-vs-plan-execute"} or gate_a_total + other_total != PRIOR_CUMULATIVE_ESTIMATE_USD:
        raise RuntimeError("Gate A/B/C raw artifacts do not reconcile to USD 0.195845.")
    if PRIOR_CUMULATIVE_ESTIMATE_USD + BATCH_CAP_USD > AUTHORIZED_LIMIT_USD:
        raise RuntimeError("Gate D cap could exceed the existing USD 1 authorization.")
    if any(batch.get("batch_id") == BATCH_ID for batch in batches):
        raise RuntimeError("Gate D batch is already in the ledger; refusing replay.")
    return ledger, {"estimated_cost_usd": str(PRIOR_CUMULATIVE_ESTIMATE_USD), "verified_result_count": len(gate_a_runs) + sum(len(batch["runs"]) for batch in batches), "historical_database_gap_usd": "0.034627", "maximum_cumulative_estimate_usd": str(PRIOR_CUMULATIVE_ESTIMATE_USD + BATCH_CAP_USD)}

def _verify_database() -> dict[str, Any]:
    with SessionLocal() as session:
        ids = set(session.scalars(select(ModelCallAttempt.batch_id).where(ModelCallAttempt.provider == "DEEPSEEK_API").distinct()).all())
        if ids != set(EXPECTED_DB_ATTEMPTS):
            raise RuntimeError("Active PostgreSQL DeepSeek batch IDs differ from the reconciled A/B/C ledger.")
        total = Decimal("0")
        attempts_total = 0
        batches: dict[str, Any] = {}
        for batch_id, expected_count in EXPECTED_DB_ATTEMPTS.items():
            batch = session.get(ModelBudgetBatch, batch_id)
            if batch is None:
                raise RuntimeError("A registered prior DeepSeek database batch is missing.")
            estimated = Decimal(batch.estimated_cost_usd or 0)
            reserved, unknown = Decimal(batch.reserved_cost_usd or 0), Decimal(batch.unknown_cost_usd or 0)
            cap = Decimal(batch.cap_usd)
            if reserved or unknown or cap > EXPECTED_DB_CAPS[batch_id] or estimated + reserved + unknown > cap:
                raise RuntimeError("A prior DeepSeek database batch has pending cost or exceeds its registered maximum cap.")
            statuses = session.scalars(select(ModelCallAttempt.status).where(ModelCallAttempt.batch_id == batch_id)).all()
            if len(statuses) != expected_count or any(status in {"RESERVED", "UNKNOWN"} for status in statuses):
                raise RuntimeError("A prior database attempt is missing, unknown, or still reserved.")
            total += estimated
            attempts_total += len(statuses)
            batches[batch_id] = {"estimated_cost_usd": str(estimated), "attempts": len(statuses)}
        if total != EXPECTED_DB_ESTIMATE_USD or PRIOR_CUMULATIVE_ESTIMATE_USD - total != Decimal("0.034627"):
            raise RuntimeError("Active PostgreSQL usage does not match the documented Gate A history gap.")
        if session.get(ModelBudgetBatch, BATCH_ID) is not None:
            raise RuntimeError("Gate D batch already exists in PostgreSQL; refusing replay.")
    return {"settled_attempt_count": attempts_total, "estimated_cost_usd": str(total), "historical_gap_reconciled_usd": "0.034627", "batches": batches}


def _read_balance(model_settings: Settings, required_cushion_usd: Decimal | None = None) -> tuple[dict[str, Any], Decimal]:
    if not model_settings.deepseek_api_key:
        raise RuntimeError("DeepSeek API credential is not configured; no model request was started.")
    try:
        response = httpx.get(BALANCE_ENDPOINT, headers={"Authorization": f"Bearer {model_settings.deepseek_api_key.get_secret_value()}"}, timeout=10.0)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Read-only API balance request failed ({exc.__class__.__name__}).") from None
    if response.status_code != 200:
        raise RuntimeError(f"Read-only API balance request returned HTTP {response.status_code}.")
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError("Read-only API balance response was invalid JSON.") from None
    if body.get("is_available") is not True or not isinstance(body.get("balance_infos"), list):
        raise RuntimeError("DeepSeek reports no readable available-balance snapshot.")
    available = Decimal("0")
    for item in body["balance_infos"]:
        if not isinstance(item, Mapping):
            continue
        try:
            amount = Decimal(str(item.get("total_balance")))
        except Exception:
            continue
        if amount < 0:
            continue
        currency = str(item.get("currency", "")).upper()
        if currency == "USD":
            available += amount
        elif currency == "CNY":
            available += amount / Decimal("10")
    required = required_cushion_usd if required_cushion_usd is not None else BATCH_CAP_USD * Decimal("2")
    if available < required:
        raise RuntimeError("Verified existing DeepSeek balance is below the registered preflight cushion.")
    return {"checked": True, "endpoint": BALANCE_ENDPOINT, "http_status": 200, "available": True, "minimum_required_usd_equivalent": str(required), "cushion_satisfied": available >= required, "balance_amount_persisted": False, "workbench_accessed": False, "top_up_or_payment_setting_changed": False}, available


def _preflight(dataset: dict[str, Any], model_settings: Settings) -> tuple[dict[str, Any], Decimal]:
    if model_settings.model_mode != "LIVE_MODEL" or model_settings.model_provider != "DEEPSEEK_API":
        raise RuntimeError("Gate D requires the validated DeepSeek live provider.")
    if model_settings.model_name != MODEL_NAME or model_settings.api_base not in {None, "https://api.deepseek.com"}:
        raise RuntimeError("Gate D allows only the registered model at the official DeepSeek API endpoint.")
    if model_settings.model_pricing_version != PRICING_VERSION or model_settings.model_input_usd_per_million_tokens != Decimal("0.30") or model_settings.model_output_usd_per_million_tokens != Decimal("1.20"):
        raise RuntimeError("Configured DeepSeek prices differ from the registered price card.")
    blockers = live_provider_configuration_blockers(model_settings)
    if blockers:
        raise RuntimeError("DeepSeek live configuration is incomplete: " + " ".join(blockers))
    if dataset["model_protocol"].get("provider_retries") != 0:
        raise RuntimeError("Gate D requires provider retries to remain disabled.")
    ledger, ledger_audit = _verify_prior_artifacts()
    database_audit = _verify_database()
    if Decimal(str(ledger.get("remaining_authorized_estimate_usd", "0"))) != Decimal("0.804155"):
        raise RuntimeError("Prior remaining DeepSeek authorization does not match verified artifacts.")
    balance, equivalent = _read_balance(model_settings)
    return {"ledger_reconciliation": ledger_audit, "database_reconciliation": database_audit, "balance_check": balance, "batch_cap_usd": str(BATCH_CAP_USD), "phase_cap_usd": str(PHASE_CAP_USD), "per_run_cap_usd": str(PER_RUN_CAP_USD), "current_estimated_deepseek_usage_usd": str(PRIOR_CUMULATIVE_ESTIMATE_USD), "maximum_cumulative_estimate_with_batch_cap_usd": str(PRIOR_CUMULATIVE_ESTIMATE_USD + BATCH_CAP_USD), "api_endpoint": "https://api.deepseek.com", "model": MODEL_NAME, "workbench_accessed": False, "balance_amount_persisted": False}, equivalent


def _run_settings(source: Settings) -> Settings:
    return source.model_copy(update={"max_cost_usd": PER_RUN_CAP_USD, "max_batch_cost_usd": BATCH_CAP_USD, "max_output_tokens": MAX_OUTPUT_TOKENS, "max_steps": 1, "max_tool_calls": 1, "budget_batch_id": BATCH_ID})


def _planning_context(case: Mapping[str, Any]) -> dict[str, Any]:
    cities = []
    for city_id in case["candidate_city_ids"]:
        city = CITY_POINTS.get(city_id)
        if city is None:
            raise RuntimeError("Registered Gate D dataset refers to an unknown static city ID.")
        cities.append({"city_id": city_id, "city_name": str(city["name"]), "island": str(city["island"]), "source_type": "STATIC_REFERENCE_DATA"})
    return {"information_condition": "CLOSED_WORLD", "candidate_city_ids": list(case["candidate_city_ids"]), "static_reference_cities": cities, "route_geometry": "UNVERIFIED", "current_prices": "UNVERIFIED", "availability": "UNVERIFIED", "data_notice": "Only synthetic request constraints and static city references are available. No live travel data were queried."}


def _evaluate(request: TripRequest, proposal: DirectPlanProposal, case: Mapping[str, Any]) -> dict[str, Any]:
    result = evaluate_direct_proposal(request, proposal, str(case["expected_outcome"]))
    allowed = {str(city_id).casefold() for city_id in case["candidate_city_ids"]}
    unsupported = sorted({day.city_id.casefold() for day in proposal.days} - allowed)
    checks = list(result.get("independent_constraint_checks", []))
    checks.append({"name": "candidate_city_scope", "passed": not unsupported, "detail": "All selected cities are in the registered static reference set." if not unsupported else "At least one selected city is outside the registered static reference set."})
    failed = [str(item["name"]) for item in checks if item.get("passed") is not True]
    if proposal.status != "FEASIBLE":
        failed.append("feasible_status")
    result["independent_constraint_checks"] = checks
    result["hard_constraint_violations"] = sorted(set(failed))
    result["task_success"] = bool(result.get("task_success")) and not failed
    result["unsupported_city_ids"] = unsupported
    return result


def _apply_seed_mutation(proposal: DirectPlanProposal, mutation: Mapping[str, Any]) -> tuple[DirectPlanProposal | None, dict[str, Any]]:
    days = list(proposal.days)
    index = int(mutation.get("day_index", -1))
    if index < 0 or index >= len(days):
        return None, {"applied": False, "reason": "TARGET_DAY_NOT_PRESENT"}
    prior = days[index]
    kind = mutation.get("kind")
    if kind == "REPLACE_DAY_CITY":
        replacement = str(mutation["city_id"])
        days[index] = prior.model_copy(update={"city_id": replacement})
        detail = {"kind": kind, "day_index": index, "prior_city_id": prior.city_id, "replacement_city_id": replacement}
    elif kind == "SHIFT_DAY_DATE":
        offset = int(mutation.get("offset_days", 0))
        days[index] = prior.model_copy(update={"date": prior.date + timedelta(days=offset)})
        detail = {"kind": kind, "day_index": index, "offset_days": offset}
    else:
        return None, {"applied": False, "reason": "UNREGISTERED_MUTATION_KIND"}
    return proposal.model_copy(update={"days": days}), {"applied": True, **detail}


def _feedback(evaluation: Mapping[str, Any]) -> list[dict[str, str]]:
    failed = list(evaluation.get("hard_constraint_violations", []))
    if not failed and not evaluation.get("task_success"):
        failed = ["feasible_task_success"]
    return [{"failed_check": str(name), "message": "This independent check failed. Revise the itinerary to satisfy the original request and all hard constraints."} for name in sorted(set(failed))]


def _error_names(evaluation: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(evaluation, Mapping):
        return set()
    errors = {str(item) for item in evaluation.get("hard_constraint_violations", [])}
    if not evaluation.get("task_success"):
        errors.add("task_success")
    return errors


def _initial_candidate_passes(evaluation: Mapping[str, Any]) -> bool:
    return evaluation.get("task_success") is True


def _condition(status: str, candidate: DirectPlanProposal | None, evaluation: dict[str, Any] | None, initial_eval: dict[str, Any] | None, rounds: list[dict[str, Any]], initial_cost: Decimal, attempt_costs: Mapping[str, Decimal]) -> dict[str, Any]:
    initial_errors, final_errors = _error_names(initial_eval), _error_names(evaluation)
    extra_cost = sum((attempt_costs.get(str(item.get("attempt_id", "")), Decimal("0")) for item in rounds), Decimal("0"))
    extra_calls = sum(bool(item.get("attempt_id")) for item in rounds)
    return {"status": status, "candidate": candidate.model_dump(mode="json") if candidate else None, "evaluation": evaluation, "reflection_rounds": rounds, "initial_hard_constraint_violations": sorted(initial_errors), "final_hard_constraint_violations": sorted(final_errors), "fixed_constraint_checks": sorted(initial_errors - final_errors), "new_hard_constraint_violations": sorted(final_errors - initial_errors), "additional_model_calls": extra_calls, "additional_estimated_cost_usd": str(extra_cost), "condition_model_calls_if_run_alone": 1 + extra_calls, "condition_estimated_cost_usd_if_run_alone": str(initial_cost + extra_cost)}

def _live_call(model_settings: Settings, request: TripRequest, context: dict[str, Any], run_id: UUID, call_kind: str) -> tuple[DirectPlanProposal | None, dict[str, Any] | None, str, bool]:
    try:
        proposal, evidence = propose_live_plan(model_settings, request, context, str(run_id), call_kind=call_kind)
        if gate_b._run_has_unknown_or_pending_cost(run_id):
            return proposal, evidence, "UNKNOWN_OR_RESERVED_COST", True
        if gate_b._model_evidence(run_id)["model_calls_without_provider_identifiers"]:
            return proposal, evidence, "PROVIDER_IDENTIFIER_MISSING", True
        print(f"settled run={str(run_id)[:8]} call={call_kind}")
        return proposal, evidence, "COMPLETED", False
    except StructuredPlanOutputError as exc:
        if gate_b._run_has_unknown_or_pending_cost(run_id):
            return None, exc.evidence, "UNKNOWN_OR_RESERVED_COST", True
        if gate_b._model_evidence(run_id)["model_calls_without_provider_identifiers"]:
            return None, exc.evidence, "PROVIDER_IDENTIFIER_MISSING", True
        return None, exc.evidence, "STRUCTURED_OUTPUT_FAILURE", True
    except ModelBudgetError:
        return None, None, "BUDGET_EXHAUSTED", True
    except Exception as exc:
        return None, {"error_type": exc.__class__.__name__}, "PROVIDER_OR_HARNESS_FAILURE", True


def _model_usage(run_id: UUID) -> dict[str, Any]:
    return gate_b._model_evidence(run_id)


def _run_case(case: Mapping[str, Any], model_settings: Settings) -> tuple[dict[str, Any], bool]:
    request = TripRequest.model_validate(case["request"])
    run_id, trip_id = gate_b._create_run(request, str(case["id"]), "REFLECTION_PILOT", live=True, budget_batch_id=BATCH_ID, run_budget_cap_usd=PER_RUN_CAP_USD, study_id=STUDY_ID)
    started = time.perf_counter()
    context = _planning_context(case)
    record: dict[str, Any] = {"scenario_id": case["id"], "information_condition": case["information_condition"], "request": request.model_dump(mode="json"), "candidate_city_ids": list(case["candidate_city_ids"]), "run_id": str(run_id), "trip_id": str(trip_id), "raw_model_outputs": [], "base_candidate": None, "seeded_candidate": None, "seed_mutation": None, "arms": {}}
    base, evidence, call_status, stop = _live_call(model_settings, request, context, run_id, "reflection_initial")
    if evidence:
        record["raw_model_outputs"].append({"kind": "initial_model_candidate" if base else "initial_structured_output_failure", **evidence})
    if base is None:
        record["initial_output_status"] = call_status
        record["run_status"] = "failed" if call_status != "STRUCTURED_OUTPUT_FAILURE" else "completed"
        record["outcome_status"] = "BUDGET_EXHAUSTED" if call_status == "BUDGET_EXHAUSTED" else call_status
        usage = _model_usage(run_id)
        record["metrics"] = {"model_calls": usage["model_calls"], "model_calls_with_provider_identifiers": usage["model_calls_with_provider_identifiers"], "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"], "estimated_cost_usd": usage["estimated_cost_usd"], "reserved_cost_usd": usage["reserved_cost_usd"], "unknown_cost_usd": usage["unknown_cost_usd"]}
        record["model_call_evidence"] = usage
        record["provider_billing_reconciliation"] = "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT"
        gate_b._finish_run(run_id, trip_id, status="failed" if stop else "completed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=None, failure_type=call_status, study_id=STUDY_ID)
        return record, stop

    record["base_candidate"] = base.model_dump(mode="json")
    base_eval = _evaluate(request, base, case)
    record["base_candidate_evaluation"] = base_eval
    if not _initial_candidate_passes(base_eval):
        record["initial_candidate_status"] = "INVALID_BEFORE_SEED"
        record["run_status"] = "failed"
        record["outcome_status"] = "BASE_CANDIDATE_NOT_VALID_BEFORE_SEED"
        record["integrity_error"] = "The preregistered base candidate failed independent validation before the seeded mutation."
        usage = _model_usage(run_id)
        record["metrics"] = _metrics_from_usage(usage)
        record["model_call_evidence"] = usage
        record["provider_billing_reconciliation"] = "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT"
        gate_b._finish_run(run_id, trip_id, status="failed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=base_eval, failure_type="InitialCandidateNotValidBeforeSeed", study_id=STUDY_ID)
        return record, True
    record["initial_candidate_status"] = "VALID_BEFORE_SEED"
    seeded, mutation_log = _apply_seed_mutation(base, case["seed_mutation"])
    record["seed_mutation"] = mutation_log
    if seeded is None:
        record["run_status"] = "failed"
        record["outcome_status"] = "SEED_MUTATION_NOT_APPLIED"
        usage = _model_usage(run_id)
        record["metrics"] = _metrics_from_usage(usage)
        record["model_call_evidence"] = usage
        gate_b._finish_run(run_id, trip_id, status="failed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=None, failure_type="SeedMutationNotApplied", study_id=STUDY_ID)
        return record, True

    seeded_eval = _evaluate(request, seeded, case)
    record["seeded_candidate"] = seeded.model_dump(mode="json")
    record["seeded_candidate_evaluation"] = seeded_eval
    initial_attempt_cost = Decimal("0")
    usage = _model_usage(run_id)
    attempts = usage["attempts"]
    initial_attempt_cost = sum((Decimal(str(item.get("estimated_cost_usd") or 0)) for item in attempts if item.get("call_kind") == "reflection_initial"), Decimal("0"))
    attempt_costs = {str(item["attempt_id"]): Decimal(str(item.get("estimated_cost_usd") or 0)) for item in attempts}
    record["arms"]["NO_REFLECTION"] = _condition("EVALUATED", seeded, seeded_eval, seeded_eval, [], initial_attempt_cost, attempt_costs)
    if stop:
        blocked = _condition("BLOCKED_UNKNOWN_OR_RESERVED_COST", seeded, seeded_eval, seeded_eval, [], initial_attempt_cost, attempt_costs)
        record["arms"]["ONE_REFLECTION_ROUND"] = blocked
        record["arms"]["BOUNDED_MULTIPLE_REFLECTION_ROUNDS"] = blocked
        record["run_status"] = "failed"
        record["outcome_status"] = "UNKNOWN_OR_RESERVED_COST"
        usage = _model_usage(run_id)
        record["metrics"] = _metrics_from_usage(usage)
        record["model_call_evidence"] = usage
        gate_b._finish_run(run_id, trip_id, status="failed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=seeded_eval, failure_type="UnknownOrReservedCost", study_id=STUDY_ID)
        return record, True
    first_feedback = _feedback(seeded_eval)
    if not first_feedback:
        record["run_status"] = "failed"
        record["outcome_status"] = "SEEDED_ERROR_NOT_DETECTED"
        record["integrity_error"] = "Preregistered mutation did not produce a validator failure."
        usage = _model_usage(run_id)
        record["metrics"] = _metrics_from_usage(usage)
        record["model_call_evidence"] = usage
        gate_b._finish_run(run_id, trip_id, status="failed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=seeded_eval, failure_type="SeededErrorNotDetected", study_id=STUDY_ID)
        return record, True

    if stop:
        blocked = _condition("BLOCKED_UNKNOWN_OR_RESERVED_COST", seeded, seeded_eval, seeded_eval, [], initial_attempt_cost, attempt_costs)
        record["arms"]["ONE_REFLECTION_ROUND"] = blocked
        record["arms"]["BOUNDED_MULTIPLE_REFLECTION_ROUNDS"] = blocked
        record["run_status"] = "failed"
        record["outcome_status"] = "UNKNOWN_OR_RESERVED_COST"
        record["metrics"] = _metrics_from_usage(usage)
        record["model_call_evidence"] = usage
        gate_b._finish_run(run_id, trip_id, status="failed", latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result=None, validation=seeded_eval, failure_type="UnknownOrReservedCost", study_id=STUDY_ID)
        return record, True

    first_context = {**context, "candidate_under_review": seeded.model_dump(mode="json"), "reflection_round": 1, "validator_feedback": first_feedback, "instruction": "Revise the supplied candidate using only the visible request and failed check names. Do not provide hidden reasoning. Preserve valid choices and all explicit constraints."}
    first, first_evidence, first_status, first_stop = _live_call(model_settings, request, first_context, run_id, "reflection_round_1")
    if first_evidence:
        record["raw_model_outputs"].append({"kind": "reflection_round_1" if first else "reflection_round_1_output_failure", **first_evidence})
    first_eval = _evaluate(request, first, case) if first else None
    usage = _model_usage(run_id)
    attempts = usage["attempts"]
    attempt_costs = {str(item["attempt_id"]): Decimal(str(item.get("estimated_cost_usd") or 0)) for item in attempts}
    first_attempt = next((item for item in attempts if item.get("call_kind") == "reflection_round_1"), None)
    first_entry: dict[str, Any] = {"round": 1, "status": first_status, "feedback": first_feedback, "candidate": first.model_dump(mode="json") if first else None, "evaluation": first_eval, "model_call_evidence": first_evidence}
    if first_attempt:
        first_entry["attempt_id"] = str(first_attempt["attempt_id"])
    one = first or seeded
    one_eval = first_eval or seeded_eval
    record["arms"]["ONE_REFLECTION_ROUND"] = _condition(first_status, one, one_eval, seeded_eval, [first_entry], initial_attempt_cost, attempt_costs)

    multi_rounds = [first_entry]
    multi = one
    multi_eval = one_eval
    multi_status = first_status
    stop = stop or first_stop
    if first and first_eval and not first_eval.get("task_success") and not stop:
        second_feedback = _feedback(first_eval)
        second_context = {**context, "candidate_under_review": first.model_dump(mode="json"), "reflection_round": 2, "validator_feedback": second_feedback, "prior_revision_summary": "The previous revision still failed an independent check.", "instruction": "Make one bounded additional revision using only the current candidate and failed check names. Do not provide hidden reasoning."}
        second, second_evidence, second_status, second_stop = _live_call(model_settings, request, second_context, run_id, "reflection_round_2")
        if second_evidence:
            record["raw_model_outputs"].append({"kind": "reflection_round_2" if second else "reflection_round_2_output_failure", **second_evidence})
        second_eval = _evaluate(request, second, case) if second else None
        usage = _model_usage(run_id)
        second_attempt = next((item for item in usage["attempts"] if item.get("call_kind") == "reflection_round_2"), None)
        second_entry: dict[str, Any] = {"round": 2, "status": second_status, "feedback": second_feedback, "candidate": second.model_dump(mode="json") if second else None, "evaluation": second_eval, "model_call_evidence": second_evidence}
        if second_attempt:
            second_entry["attempt_id"] = str(second_attempt["attempt_id"])
        multi_rounds.append(second_entry)
        multi = second or first
        multi_eval = second_eval or first_eval
        multi_status = second_status
        stop = stop or second_stop
    elif first and first_eval and first_eval.get("task_success"):
        multi_status = "STOPPED_AFTER_ONE_SUCCESSFUL_ROUND"
    record["arms"]["BOUNDED_MULTIPLE_REFLECTION_ROUNDS"] = _condition(multi_status, multi, multi_eval, seeded_eval, multi_rounds, initial_attempt_cost, attempt_costs)

    usage = _model_usage(run_id)
    record["metrics"] = {"model_calls": usage["model_calls"], "model_calls_with_provider_identifiers": usage["model_calls_with_provider_identifiers"], "model_calls_without_provider_identifiers": usage["model_calls_without_provider_identifiers"], "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"], "estimated_cost_usd": usage["estimated_cost_usd"], "reserved_cost_usd": usage["reserved_cost_usd"], "unknown_cost_usd": usage["unknown_cost_usd"], "reflection_revision_calls": sum(item.get("call_kind") in {"reflection_round_1", "reflection_round_2"} for item in usage["attempts"])}
    record["model_call_evidence"] = usage
    record["run_status"] = "failed" if stop else "completed"
    record["outcome_status"] = "PASS" if any((arm.get("evaluation") or {}).get("task_success") is True for arm in record["arms"].values()) else "FAIL"
    record["provider_billing_reconciliation"] = "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT"
    record["finished_at"] = datetime.now(timezone.utc).isoformat()
    final_eval = record["arms"].get("BOUNDED_MULTIPLE_REFLECTION_ROUNDS", {}).get("evaluation")
    gate_b._finish_run(run_id, trip_id, status=record["run_status"], latency_ms=int((time.perf_counter()-started)*1000), tool_call_count=0, result={"study_id": STUDY_ID, "arms": record["arms"]}, validation=final_eval if isinstance(final_eval, dict) else seeded_eval, failure_type="LiveCallStopped" if stop else None, study_id=STUDY_ID)
    return record, stop

def _metrics_from_usage(usage: Mapping[str, Any]) -> dict[str, Any]:
    return {key: usage.get(key) for key in ("model_calls", "model_calls_with_provider_identifiers", "model_calls_without_provider_identifiers", "input_tokens", "output_tokens", "estimated_cost_usd", "reserved_cost_usd", "unknown_cost_usd")}


def _study_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {"task_count": len(records), "arms": {}, "paired_comparison": []}
    for arm in ARMS:
        rows = [record.get("arms", {}).get(arm, {}) for record in records]
        evaluated = [row for row in rows if isinstance(row.get("evaluation"), Mapping)]
        successes = sum(bool(row["evaluation"].get("task_success")) for row in evaluated)
        summary["arms"][arm] = {"evaluated_tasks": len(evaluated), "successes": successes, "task_success_rate": successes / len(evaluated) if evaluated else None, "mean_additional_model_calls": sum(int(row.get("additional_model_calls", 0)) for row in evaluated) / len(evaluated) if evaluated else None}
    for record in records:
        arms = record.get("arms", {})
        if all(arm in arms and isinstance(arms[arm].get("evaluation"), Mapping) for arm in ARMS):
            summary["paired_comparison"].append({"scenario_id": record["scenario_id"], "success": {arm: bool(arms[arm]["evaluation"].get("task_success")) for arm in ARMS}})
    return summary


def _write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    fields = ["scenario_id", "arm", "status", "task_success", "initial_hard_constraint_violations", "final_hard_constraint_violations", "fixed_constraint_checks", "new_hard_constraint_violations", "additional_model_calls", "condition_model_calls_if_run_alone", "condition_estimated_cost_usd_if_run_alone", "physical_run_model_calls", "input_tokens", "output_tokens", "estimated_cost_usd", "reserved_cost_usd", "unknown_cost_usd"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            metrics = record.get("metrics", {})
            for arm in ARMS:
                condition = record.get("arms", {}).get(arm, {})
                evaluation = condition.get("evaluation") or {}
                writer.writerow({"scenario_id": record.get("scenario_id"), "arm": arm, "status": condition.get("status", "NOT_TESTED"), "task_success": evaluation.get("task_success"), "initial_hard_constraint_violations": ";".join(condition.get("initial_hard_constraint_violations", [])), "final_hard_constraint_violations": ";".join(condition.get("final_hard_constraint_violations", [])), "fixed_constraint_checks": ";".join(condition.get("fixed_constraint_checks", [])), "new_hard_constraint_violations": ";".join(condition.get("new_hard_constraint_violations", [])), "additional_model_calls": condition.get("additional_model_calls", 0), "condition_model_calls_if_run_alone": condition.get("condition_model_calls_if_run_alone"), "condition_estimated_cost_usd_if_run_alone": condition.get("condition_estimated_cost_usd_if_run_alone"), "physical_run_model_calls": metrics.get("model_calls"), "input_tokens": metrics.get("input_tokens"), "output_tokens": metrics.get("output_tokens"), "estimated_cost_usd": metrics.get("estimated_cost_usd"), "reserved_cost_usd": metrics.get("reserved_cost_usd"), "unknown_cost_usd": metrics.get("unknown_cost_usd")})


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    def serialize(value: Any) -> str:
        if isinstance(value, Decimal):
            return str(value)
        raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")

    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=serialize) + "\n", encoding="utf-8")
    temp.replace(path)


def _database_batch_snapshot() -> dict[str, Any]:
    with SessionLocal() as session:
        batch = session.get(ModelBudgetBatch, BATCH_ID)
        if batch is None:
            return {"batch_id": BATCH_ID, "exists": False}
        estimated, reserved, unknown = (Decimal(batch.estimated_cost_usd or 0), Decimal(batch.reserved_cost_usd or 0), Decimal(batch.unknown_cost_usd or 0))
        return {"batch_id": BATCH_ID, "exists": True, "cap_usd": str(batch.cap_usd), "estimated_cost_usd": str(estimated), "reserved_cost_usd": str(reserved), "unknown_cost_usd": str(unknown), "remaining_usd": str(max(Decimal("0"), Decimal(batch.cap_usd) - estimated - reserved - unknown))}


def _update_usage_ledger(bundle: dict[str, Any], result_path: Path, csv_path: Path) -> None:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if any(item.get("batch_id") == BATCH_ID for item in ledger.get("additional_batches", [])):
        raise RuntimeError("Gate D batch already exists in the cumulative usage ledger; refusing to overwrite it.")
    if Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1"))) != PRIOR_CUMULATIVE_ESTIMATE_USD:
        raise RuntimeError("The cumulative DeepSeek ledger changed during Gate D execution.")
    rows = [record.get("metrics", {}) for record in bundle["case_records"]]
    estimated = sum((Decimal(str(row.get("estimated_cost_usd") or 0)) for row in rows), Decimal("0"))
    reserved = sum((Decimal(str(row.get("reserved_cost_usd") or 0)) for row in rows), Decimal("0"))
    unknown = sum((Decimal(str(row.get("unknown_cost_usd") or 0)) for row in rows), Decimal("0"))
    calls = sum(int(row.get("model_calls", 0) or 0) for row in rows)
    identified = sum(int(row.get("model_calls_with_provider_identifiers", 0) or 0) for row in rows)
    input_tokens = sum(int(row.get("input_tokens", 0) or 0) for row in rows)
    output_tokens = sum(int(row.get("output_tokens", 0) or 0) for row in rows)
    batch = {"batch_id": BATCH_ID, "study_id": "reflection-repair", "cap_usd": str(BATCH_CAP_USD), "phase_cap_usd": str(PHASE_CAP_USD), "estimated_cost_usd": str(estimated), "reserved_cost_usd": str(reserved), "unknown_cost_usd": str(unknown), "remaining_cap_usd": str(max(Decimal("0"), BATCH_CAP_USD - estimated - reserved - unknown)), "model_calls": calls, "provider_request_ids_recorded": identified, "provider_response_ids_recorded": identified, "input_tokens": input_tokens, "output_tokens": output_tokens, "runs": [{"execution_label": "PRIMARY_SEEDED_REPAIR_PILOT", "source_git_sha": bundle["source_git_sha"], "dataset_sha256": bundle["dataset_sha256"], "result_file": result_path.name, "result_sha256": hashlib.sha256(result_path.read_bytes()).hexdigest(), "csv_file": csv_path.name, "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(), "study_status": bundle["study_status"], "model_calls": calls, "provider_request_ids_recorded": identified, "provider_response_ids_recorded": identified, "input_tokens": input_tokens, "output_tokens": output_tokens, "estimated_cost_usd": str(estimated), "reserved_cost_usd": str(reserved), "unknown_cost_usd": str(unknown), "billing_reconciliation": "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT"}]}
    ledger.setdefault("additional_batches", []).append(batch)
    cumulative = PRIOR_CUMULATIVE_ESTIMATE_USD + estimated
    ledger["cumulative_estimated_deepseek_research_usage_usd"] = str(cumulative)
    ledger["cumulative_reserved_cost_usd"] = str(reserved)
    ledger["cumulative_unknown_cost_usd"] = str(unknown)
    ledger["remaining_authorized_estimate_usd"] = str(max(Decimal("0"), AUTHORIZED_LIMIT_USD - cumulative - reserved - unknown))
    ledger["maximum_cumulative_estimate_after_gate_d_cap_usd"] = str(PRIOR_CUMULATIVE_ESTIMATE_USD + BATCH_CAP_USD)
    LEDGER_PATH.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def main() -> int:
    args = _arguments()
    dataset, dataset_sha = _load_dataset()
    source_sha, dirty = _git_state()
    if dirty:
        raise SystemExit("Live Gate D execution requires all source and registration changes committed.")
    output_path = args.output.resolve()
    csv_path = output_path.with_suffix(".csv")
    if output_path.exists() or csv_path.exists():
        raise SystemExit("Refusing to overwrite existing Gate D evidence.")
    preflight, balance_before = _preflight(dataset, settings)
    run_settings = _run_settings(settings)
    bundle: dict[str, Any] = {
        "study_id": STUDY_ID,
        "study_status": "LIVE_EXECUTION_IN_PROGRESS",
        "analysis_status": "PILOT_IN_PROGRESS",
        "preregistration_status": dataset["study_status"],
        "source_git_sha": source_sha,
        "worktree_dirty_at_start": dirty,
        "dataset_version": dataset["dataset_version"],
        "dataset_sha256": dataset_sha,
        "prompt_version": PROMPT_VERSION,
        "execution_mode": "LIVE_DEEPSEEK_API_WITH_SYNTHETIC_REQUESTS_AND_STATIC_CITY_REFERENCES",
        "model_provider": settings.model_provider,
        "model_identifier": settings.model_name,
        "pricing_version": settings.model_pricing_version,
        "api_key_recorded": False,
        "api_base_recorded": False,
        "workbench_accessed": False,
        "provider_retries": 0,
        "batch_id": BATCH_ID,
        "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "phase_budget_cap_usd": str(PHASE_CAP_USD),
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_output_tokens": MAX_OUTPUT_TOKENS,
        "maximum_reflection_rounds": MAX_REFLECTION_ROUNDS,
        "preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "case_records": [],
        "stopping_reason": None,
    }
    _write_json(output_path, bundle)
    stop = False
    for case in dataset["cases"]:
        if stop:
            bundle["case_records"].append({"scenario_id": case["id"], "run_status": "blocked", "outcome_status": "BLOCKED", "reason": bundle["stopping_reason"], "arms": {}})
            continue
        record, should_stop = _run_case(case, run_settings)
        bundle["case_records"].append(record)
        totals = {key: sum((Decimal(str(row.get("metrics", {}).get(key) or 0)) for row in bundle["case_records"]), Decimal("0")) for key in ("estimated_cost_usd", "reserved_cost_usd", "unknown_cost_usd")}
        bundle.update(totals)
        bundle["remaining_batch_budget_usd"] = str(max(Decimal("0"), BATCH_CAP_USD - totals["estimated_cost_usd"] - totals["reserved_cost_usd"] - totals["unknown_cost_usd"]))
        bundle["remaining_phase_budget_usd"] = str(max(Decimal("0"), PHASE_CAP_USD - totals["estimated_cost_usd"] - totals["reserved_cost_usd"] - totals["unknown_cost_usd"]))
        bundle["remaining_authorized_estimate_usd"] = str(max(Decimal("0"), AUTHORIZED_LIMIT_USD - PRIOR_CUMULATIVE_ESTIMATE_USD - totals["estimated_cost_usd"] - totals["reserved_cost_usd"] - totals["unknown_cost_usd"]))
        if should_stop:
            stop = True
            bundle["stopping_reason"] = "Stopped after provider/harness failure, unknown or reserved cost, ModelBudgetError, or integrity failure. No retry was made."
        bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(output_path, bundle)
    bundle["study_status"] = "PARTIAL_STOPPED" if stop else "COMPLETED"
    bundle["analysis_status"] = "PILOT_PARTIAL_STOPPED" if stop else "PILOT_COMPLETED"
    bundle["study_summary"] = _study_summary(bundle["case_records"])
    try:
        postflight, balance_after = _read_balance(settings, required_cushion_usd=Decimal("0"))
        bundle["postflight_balance_check"] = {**postflight, "balance_decreased": balance_after < balance_before, "balance_amount_persisted": False}
    except Exception as exc:
        bundle["postflight_balance_check"] = {"checked": False, "error_type": exc.__class__.__name__, "balance_amount_persisted": False, "workbench_accessed": False}
    bundle["database_batch_ledger_after"] = _database_batch_snapshot()
    bundle["billing_reconciliation"] = "TOKEN_USAGE_ESTIMATE_ONLY; PROVIDER TRANSACTION STATEMENT NOT AVAILABLE"
    bundle["csv_evidence_file"] = str(csv_path)
    _write_csv(csv_path, bundle["case_records"])
    bundle["csv_evidence_sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    _write_json(output_path, bundle)
    _update_usage_ledger(bundle, output_path, csv_path)
    bundle_sha = hashlib.sha256(output_path.read_bytes()).hexdigest()
    print(json.dumps({"study_id": STUDY_ID, "study_status": bundle["study_status"], "analysis_status": bundle["analysis_status"], "record_count": len(bundle["case_records"]), "model_calls": sum(int(row.get("metrics", {}).get("model_calls", 0) or 0) for row in bundle["case_records"]), "estimated_cost_usd": bundle.get("estimated_cost_usd", "0"), "reserved_cost_usd": bundle.get("reserved_cost_usd", "0"), "unknown_cost_usd": bundle.get("unknown_cost_usd", "0"), "result_sha256": bundle_sha, "workbench_accessed": False, "balance_amount_printed": False}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
