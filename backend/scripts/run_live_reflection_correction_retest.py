from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.agent.budget import ModelBudgetError
from app.agent.provider import StructuredPlanOutputError
from app.config.settings import live_provider_configuration_blockers, settings
from app.persistence.db import SessionLocal
from app.persistence.models import AgentEvent, AgentRun, ModelBudgetBatch, ModelCallAttempt
from scripts import run_live_reflection_study as gate_d

STUDY_ID = "reflection-repair-correction-v3"
BATCH_ID = "voyagemind-v2.0-deepseek-gate-d-reflection-v3"
DATASET_SHA256 = "17e2f219c83820e19691ff7a099b9191c8a3a6843b5704ba06d90f4f8e1b3234"
PRIOR_CUMULATIVE_USD = Decimal("0.197858")
PRIOR_DATABASE_USD = Decimal("0.163231")
PRIOR_GATE_D_ACTUAL_USD = Decimal("0.002013")
PHASE_CAP_USD = Decimal("0.120000")
BATCH_CAP_USD = Decimal("0.040000")
PER_RUN_CAP_USD = Decimal("0.013000")
AUTHORIZED_LIMIT_USD = Decimal("1.000000")
MODEL_NAME = "deepseek-flash"
PRICING_VERSION = "deepseek-official-pricing-2026-12-07-peak"
REPO_ROOT = Path(__file__).resolve().parents[2]
RESULT_DIR = REPO_ROOT / "research" / "results" / "v1.1.0"
LEDGER_PATH = RESULT_DIR / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
DATASET_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "evaluation"
    / "datasets"
    / "reflection-repair-v3.json"
)
OUTPUT_PATH = RESULT_DIR / "REFLECTION_DEEPSEEK_V3.json"
EXPECTED_CASE_IDS = (
    "reflection-date-order-03",
    "reflection-excluded-city-04",
)
EXPECTED_PRIOR_BATCHES = {
    "voyagemind-v2.0-deepseek-gate-a": (20, Decimal("0.016758"), Decimal("0.250000")),
    "voyagemind-v2.0-deepseek-gate-b": (64, Decimal("0.067920"), Decimal("0.250000")),
    "voyagemind-v2.0-deepseek-gate-c": (30, Decimal("0.035691"), Decimal("0.180000")),
    "voyagemind-v2.0-deepseek-gate-c-v2": (30, Decimal("0.040849"), Decimal("0.140000")),
    "voyagemind-v2.0-deepseek-gate-d-reflection-v1": (2, Decimal("0.001362"), Decimal("0.080000")),
    "voyagemind-v2.0-deepseek-gate-d-reflection-v2": (1, Decimal("0.000651"), Decimal("0.040000")),
}


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the frozen Gate D v3 correction retest on only cases 03 and 04."
    )
    parser.add_argument("--mode", choices=("live",), required=True)
    return parser.parse_args()


def _install_shared_runner_profile() -> None:
    """Set the shared case runner to this frozen correction batch profile."""
    gate_d.STUDY_ID = STUDY_ID
    gate_d.BATCH_ID = BATCH_ID
    gate_d.BATCH_CAP_USD = BATCH_CAP_USD
    gate_d.PHASE_CAP_USD = PHASE_CAP_USD
    gate_d.PER_RUN_CAP_USD = PER_RUN_CAP_USD
    gate_d.MAX_OUTPUT_TOKENS = 900
    gate_d.MAX_REFLECTION_ROUNDS = 2
    gate_d.PROMPT_VERSION = "voyagemind-gate-d-seeded-repair-json-v1"


def _git_state() -> tuple[str, bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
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
    return commit, dirty


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_file(directory: Path, filename: Any, expected_hash: Any) -> Path:
    if not isinstance(filename, str) or not isinstance(expected_hash, str):
        raise RuntimeError("A prior ledger row omits its result filename or SHA-256.")
    path = (directory / filename).resolve()
    if path.parent != directory.resolve() or not path.is_file() or _sha256(path) != expected_hash:
        raise RuntimeError("A prior evidence artifact is missing or hash-mismatched.")
    return path


def _verify_ledger() -> dict[str, Any]:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if ledger.get("provider") != "DEEPSEEK_API" or ledger.get("model") != MODEL_NAME:
        raise RuntimeError("The usage ledger provider/model does not match this correction retest.")
    if Decimal(str(ledger.get("authorized_research_limit_usd", "0"))) != AUTHORIZED_LIMIT_USD:
        raise RuntimeError("The existing DeepSeek authorization differs from USD 1.")
    if (
        Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1")))
        != PRIOR_CUMULATIVE_USD
    ):
        raise RuntimeError("The pre-registered cumulative DeepSeek estimate changed.")
    if (
        Decimal(str(ledger.get("remaining_authorized_estimate_usd", "-1")))
        != AUTHORIZED_LIMIT_USD - PRIOR_CUMULATIVE_USD
    ):
        raise RuntimeError("The remaining DeepSeek authorization does not reconcile.")
    campaign, batches, gate_a_runs = (
        ledger.get("campaign"),
        ledger.get("additional_batches"),
        ledger.get("runs"),
    )
    if (
        not isinstance(campaign, Mapping)
        or not isinstance(batches, list)
        or not isinstance(gate_a_runs, list)
    ):
        raise RuntimeError("The cumulative DeepSeek ledger is incomplete.")
    if any(
        Decimal(str(row.get("reserved_cost_usd", "0") or 0))
        or Decimal(str(row.get("unknown_cost_usd", "0") or 0))
        for row in batches
    ):
        raise RuntimeError("The ledger contains pending or unknown DeepSeek cost.")

    def verify_rows(rows: list[Any]) -> Decimal:
        total = Decimal("0")
        for row in rows:
            if not isinstance(row, Mapping):
                raise RuntimeError("A prior ledger result row is malformed.")
            result_path = _verify_file(RESULT_DIR, row.get("result_file"), row.get("result_sha256"))
            artifact = json.loads(result_path.read_text(encoding="utf-8"))
            amount = Decimal(
                str(row.get("estimated_cost_usd", artifact.get("estimated_cost_usd", "-1")) or 0)
            )
            if row.get("reserved_cost_usd") and Decimal(str(row["reserved_cost_usd"])):
                raise RuntimeError("A prior result has reserved usage.")
            if row.get("unknown_cost_usd") and Decimal(str(row["unknown_cost_usd"])):
                raise RuntimeError("A prior result has unknown usage.")
            csv_name, csv_hash = row.get("csv_file"), row.get("csv_sha256")
            if csv_name or csv_hash:
                _verify_file(RESULT_DIR, csv_name, csv_hash)
            if artifact.get("workbench_accessed") is True:
                raise RuntimeError(
                    "A prior artifact violates the registered no-Workbench boundary."
                )
            total += amount
        return total

    campaign_total = verify_rows(gate_a_runs)
    if campaign_total != Decimal(str(campaign.get("estimated_cost_usd", "-1"))):
        raise RuntimeError("Hash-verified Gate A evidence does not match the campaign total.")
    total = campaign_total
    batch_ids: set[str] = set()
    for batch in batches:
        batch_id = str(batch.get("batch_id", ""))
        if not batch_id or batch_id in batch_ids or batch_id == BATCH_ID:
            raise RuntimeError(
                "The ledger contains a duplicate or already-used correction batch ID."
            )
        batch_ids.add(batch_id)
        rows = batch.get("runs")
        if not isinstance(rows, list):
            raise RuntimeError("A prior batch omits raw result rows.")
        batch_total = verify_rows(rows)
        if batch_total != Decimal(str(batch.get("estimated_cost_usd", "-1"))):
            raise RuntimeError("Hash-verified prior artifacts do not sum to their batch estimate.")
        initial_progress = batch.get("initial_progress_file")
        if initial_progress:
            _verify_file(RESULT_DIR, initial_progress, batch.get("initial_progress_sha256"))
        total += batch_total
    if total != PRIOR_CUMULATIVE_USD or total != Decimal(
        str(ledger["cumulative_estimated_deepseek_research_usage_usd"])
    ):
        raise RuntimeError(
            "Hash-verified Gate A/B/C/D evidence does not reconcile to the frozen baseline."
        )

    partial = next(
        (
            row
            for row in batches
            if row.get("batch_id") == "voyagemind-v2.0-deepseek-gate-d-reflection-v1"
        ),
        None,
    )
    if not partial or partial.get("study_id") != "reflection-repair-v1-partial":
        raise RuntimeError("The stopped Gate D parent batch is not registered as partial evidence.")
    reconstruction = _verify_file(
        RESULT_DIR,
        "REFLECTION_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.json",
        next(
            row
            for row in partial["runs"]
            if row.get("result_file") == "REFLECTION_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.json"
        ).get("result_sha256"),
    )
    parent_result = json.loads(reconstruction.read_text(encoding="utf-8"))
    if parent_result.get("exposure", {}).get("raw_initial_model_output_persisted") is not False:
        raise RuntimeError(
            "The parent Gate D evidence no longer declares its initial raw output unavailable."
        )
    stopped_retest = next(
        (
            row
            for row in batches
            if row.get("batch_id") == "voyagemind-v2.0-deepseek-gate-d-reflection-v2"
        ),
        None,
    )
    if not stopped_retest or stopped_retest.get("study_id") != "reflection-repair-correction-v2":
        raise RuntimeError("The stopped Gate D v2 correction batch is not registered separately.")
    stopped_run = next(
        row
        for row in stopped_retest["runs"]
        if row.get("result_file") == "REFLECTION_DEEPSEEK_V2.json"
    )
    stopped_path = _verify_file(
        RESULT_DIR, stopped_run.get("result_file"), stopped_run.get("result_sha256")
    )
    stopped_result = json.loads(stopped_path.read_text(encoding="utf-8"))
    first_case = stopped_result.get("case_records", [{}])[0]
    if (
        stopped_result.get("study_status") != "PARTIAL_STOPPED"
        or stopped_result.get("database_result_reconciliation") != "MATCHED"
        or first_case.get("scenario_id") != "reflection-required-stop-02"
        or first_case.get("outcome_status") != "SEEDED_ERROR_NOT_DETECTED"
        or stopped_result.get("model_calls") != 1
    ):
        raise RuntimeError(
            "The prior Gate D v2 integrity stop does not match its frozen post-run evidence."
        )
    return ledger


def _verify_database() -> dict[str, Any]:
    with SessionLocal() as session:
        ids = set(
            session.scalars(
                select(ModelCallAttempt.batch_id)
                .where(ModelCallAttempt.provider == "DEEPSEEK_API")
                .distinct()
            ).all()
        )
        if ids != set(EXPECTED_PRIOR_BATCHES):
            raise RuntimeError(
                "PostgreSQL DeepSeek batches differ from the frozen A/B/C/D-v1/v2 reconciliation."
            )
        total = Decimal("0")
        count = 0
        batches: dict[str, Any] = {}
        for batch_id, (
            expected_count,
            expected_cost,
            maximum_cap,
        ) in EXPECTED_PRIOR_BATCHES.items():
            batch = session.get(ModelBudgetBatch, batch_id)
            if batch is None:
                raise RuntimeError("A registered prior DeepSeek budget batch is missing.")
            attempts = session.scalars(
                select(ModelCallAttempt).where(ModelCallAttempt.batch_id == batch_id)
            ).all()
            estimated = Decimal(batch.estimated_cost_usd or 0)
            reserved = Decimal(batch.reserved_cost_usd or 0)
            unknown = Decimal(batch.unknown_cost_usd or 0)
            cap = Decimal(batch.cap_usd)
            if (
                len(attempts) != expected_count
                or estimated != expected_cost
                or reserved
                or unknown
                or cap > maximum_cap
                or estimated + reserved + unknown > cap
            ):
                raise RuntimeError(
                    "A prior database batch differs from the registered settled cost/count/cap snapshot."
                )
            if any(item.status in {"RESERVED", "UNKNOWN"} for item in attempts):
                raise RuntimeError("A prior model call remains reserved or unknown.")
            batches[batch_id] = {
                "attempts": len(attempts),
                "estimated_cost_usd": str(estimated),
                "cap_usd": str(cap),
            }
            total += estimated
            count += len(attempts)
    if total != PRIOR_DATABASE_USD or count != 147:
        raise RuntimeError(
            "The PostgreSQL prior DeepSeek total differs from USD 0.163231 / 147 settled calls."
        )
    return {
        "settled_attempt_count": count,
        "estimated_cost_usd": str(total),
        "historical_ledger_gap_usd": "0.034627",
        "batches": batches,
    }


def _preflight(dataset: dict[str, Any]) -> dict[str, Any]:
    if (
        settings.model_mode != "LIVE_MODEL"
        or settings.model_provider != "DEEPSEEK_API"
        or settings.model_name != MODEL_NAME
    ):
        raise RuntimeError(
            "The correction retest requires the registered DeepSeek live model configuration."
        )
    if settings.api_base not in {None, "https://api.deepseek.com"}:
        raise RuntimeError("Only the official DeepSeek API origin is allowed.")
    if (
        settings.model_pricing_version != PRICING_VERSION
        or settings.model_input_usd_per_million_tokens != Decimal("0.30")
        or settings.model_output_usd_per_million_tokens != Decimal("1.20")
    ):
        raise RuntimeError("The configured provider price card differs from the preregistration.")
    blockers = live_provider_configuration_blockers(settings)
    if blockers:
        raise RuntimeError("The registered DeepSeek provider configuration is incomplete.")
    ledger = _verify_ledger()
    database = _verify_database()
    balance, _amount = gate_d._read_balance(settings, required_cushion_usd=BATCH_CAP_USD * 2)
    return {
        "ledger_reconciliation": {
            "cumulative_estimated_cost_usd": str(
                ledger["cumulative_estimated_deepseek_research_usage_usd"]
            ),
            "remaining_authorized_estimate_usd": str(ledger["remaining_authorized_estimate_usd"]),
            "verified_gate_d_parent_status": "V1_AND_V2_SEPARATELY_STOPPED; V3_USES_ONLY_CASES_03_04",
        },
        "database_reconciliation": database,
        "balance_check": balance,
        "batch_cap_usd": str(BATCH_CAP_USD),
        "phase_cap_usd": str(PHASE_CAP_USD),
        "per_run_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_cumulative_estimate_after_gate_d_phase_cap_usd": "0.315845",
        "provider_retries": 0,
        "api_endpoint": "https://api.deepseek.com",
        "model": MODEL_NAME,
        "workbench_accessed": False,
        "balance_amount_persisted": False,
        "top_up_or_payment_setting_changed": False,
    }


def _database_batch_snapshot() -> dict[str, Any]:
    with SessionLocal() as session:
        batch = session.get(ModelBudgetBatch, BATCH_ID)
        attempts = session.scalars(
            select(ModelCallAttempt)
            .where(ModelCallAttempt.batch_id == BATCH_ID)
            .order_by(ModelCallAttempt.created_at)
        ).all()
        run_ids = [item.run_id for item in attempts]
        events = (
            session.scalars(
                select(AgentEvent).where(AgentEvent.run_id.in_(run_ids)).order_by(AgentEvent.id)
            ).all()
            if run_ids
            else []
        )
    if batch is None:
        return {"batch_id": BATCH_ID, "exists": False, "attempt_count": len(attempts)}
    statuses: dict[str, int] = {}
    for attempt in attempts:
        statuses[attempt.status] = statuses.get(attempt.status, 0) + 1
    identified = {
        str(event.data_json.get("attempt_id"))
        for event in events
        if event.event_type in {"model.call.estimated", "model.call.usage_unknown"}
        and isinstance(event.data_json, dict)
        and (
            event.data_json.get("provider_request_id")
            or event.data_json.get("provider_response_id")
        )
    }
    return {
        "batch_id": BATCH_ID,
        "exists": True,
        "cap_usd": str(batch.cap_usd),
        "estimated_cost_usd": str(batch.estimated_cost_usd),
        "reserved_cost_usd": str(batch.reserved_cost_usd),
        "unknown_cost_usd": str(batch.unknown_cost_usd),
        "input_tokens": batch.input_tokens,
        "output_tokens": batch.output_tokens,
        "attempt_count": len(attempts),
        "model_calls_with_provider_identifiers": len(identified),
        "attempt_status_counts": statuses,
    }


def _run_ids_for_batch() -> set[str]:
    with SessionLocal() as session:
        return {
            str(value)
            for value in session.scalars(
                select(AgentRun.id).where(AgentRun.budget_batch_id == BATCH_ID)
            ).all()
        }


def _recover_case_after_exception(
    case: Mapping[str, Any], known_run_ids: set[str], exc: Exception
) -> dict[str, Any]:
    with SessionLocal() as session:
        runs = session.scalars(
            select(AgentRun)
            .where(AgentRun.budget_batch_id == BATCH_ID)
            .order_by(AgentRun.created_at)
        ).all()
        run = next((item for item in reversed(runs) if str(item.id) not in known_run_ids), None)
    if run is None:
        return {
            "scenario_id": case["id"],
            "registered_case": case,
            "run_status": "failed",
            "outcome_status": "STOPPED_AFTER_HARNESS_ERROR_BEFORE_RUN_PERSISTENCE",
            "harness_error_type": exc.__class__.__name__,
            "metrics": {
                "model_calls": 0,
                "model_calls_with_provider_identifiers": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "estimated_cost_usd": "0",
                "reserved_cost_usd": "0",
                "unknown_cost_usd": "0",
            },
            "arms": {},
        }
    usage = gate_d._model_usage(run.id)
    result = run.final_result_json if isinstance(run.final_result_json, dict) else {}
    return {
        "scenario_id": case["id"],
        "registered_case": case,
        "run_id": str(run.id),
        "trip_id": str(run.trip_id),
        "run_status": "failed",
        "outcome_status": "STOPPED_AFTER_HARNESS_ERROR_RECOVERED_FROM_DATABASE",
        "harness_error_type": exc.__class__.__name__,
        "initial_raw_model_output_persisted": False,
        "database_final_result_json": result,
        "model_call_evidence": usage,
        "metrics": gate_d._metrics_from_usage(usage),
        "arms": result.get("arms", {}),
        "provider_billing_reconciliation": "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT",
    }


def _totals(records: list[dict[str, Any]]) -> dict[str, Any]:
    fields = ("estimated_cost_usd", "reserved_cost_usd", "unknown_cost_usd")
    output: dict[str, Any] = {}
    for field in fields:
        value = sum(
            (Decimal(str(record.get("metrics", {}).get(field) or 0)) for record in records),
            Decimal("0"),
        )
        output[field] = str(value)
    for field in (
        "model_calls",
        "model_calls_with_provider_identifiers",
        "input_tokens",
        "output_tokens",
    ):
        output[field] = sum(int(record.get("metrics", {}).get(field) or 0) for record in records)
    return output


def _update_ledger(
    bundle: dict[str, Any], result_path: Path, csv_path: Path, source_sha: str
) -> None:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    if (
        Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "-1")))
        != PRIOR_CUMULATIVE_USD
    ):
        raise RuntimeError("The cumulative DeepSeek ledger changed during the correction retest.")
    if any(item.get("batch_id") == BATCH_ID for item in ledger.get("additional_batches", [])):
        raise RuntimeError(
            "The correction batch ID already exists; refusing to overwrite ledger evidence."
        )
    totals = {key: bundle.get(key, value) for key, value in _totals(bundle["case_records"]).items()}
    run = {
        "execution_label": "CORRECTION_RETEST_UNCALLED_CASES_ONLY",
        "source_git_sha": source_sha,
        "dataset_sha256": DATASET_SHA256,
        "result_file": result_path.name,
        "result_sha256": _sha256(result_path),
        "csv_file": csv_path.name,
        "csv_sha256": _sha256(csv_path),
        "study_status": bundle["study_status"],
        **totals,
        "raw_initial_output_recorded_case_count": sum(
            any(
                str(output.get("kind", "")).startswith("initial_")
                for output in record.get("raw_model_outputs", [])
            )
            for record in bundle["case_records"]
        ),
        "raw_initial_output_missing_case_count": sum(
            int(record.get("metrics", {}).get("model_calls", 0) or 0) > 0
            and not any(
                str(output.get("kind", "")).startswith("initial_")
                for output in record.get("raw_model_outputs", [])
            )
            for record in bundle["case_records"]
        ),
        "billing_reconciliation": "TOKEN_USAGE_ESTIMATE_ONLY; NO TRANSACTION-LEVEL STATEMENT",
    }
    batch = {
        "batch_id": BATCH_ID,
        "study_id": STUDY_ID,
        "cap_usd": str(BATCH_CAP_USD),
        "phase_cap_usd": str(PHASE_CAP_USD),
        **totals,
        "remaining_cap_usd": str(
            max(
                Decimal("0"),
                BATCH_CAP_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        ),
        "balance_preflight": "AVAILABLE_AND_ABOVE_TWO_TIMES_BATCH_CAP; AMOUNT_NOT_PERSISTED",
        "balance_postflight": "AVAILABLE; AMOUNT_NOT_PERSISTED"
        if bundle.get("postflight_balance_check", {}).get("checked")
        else "CHECK_FAILED_OR_UNAVAILABLE; AMOUNT_NOT_PERSISTED",
        "provider_retries": 0,
        "workbench_accessed": False,
        "top_up_or_payment_setting_changed": False,
        "runs": [run],
    }
    ledger.setdefault("additional_batches", []).append(batch)
    cumulative = PRIOR_CUMULATIVE_USD + Decimal(totals["estimated_cost_usd"])
    ledger["cumulative_estimated_deepseek_research_usage_usd"] = str(cumulative)
    ledger["cumulative_reserved_cost_usd"] = str(Decimal(totals["reserved_cost_usd"]))
    ledger["cumulative_unknown_cost_usd"] = str(Decimal(totals["unknown_cost_usd"]))
    ledger["remaining_authorized_estimate_usd"] = str(
        max(
            Decimal("0"),
            AUTHORIZED_LIMIT_USD
            - cumulative
            - Decimal(totals["reserved_cost_usd"])
            - Decimal(totals["unknown_cost_usd"]),
        )
    )
    ledger["maximum_cumulative_estimate_after_gate_d_phase_cap_usd"] = "0.315845"
    temp = LEDGER_PATH.with_suffix(LEDGER_PATH.suffix + ".tmp")
    temp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(LEDGER_PATH)


def main() -> int:
    _arguments()
    raw = DATASET_PATH.read_bytes()
    dataset = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if (
        digest != DATASET_SHA256
        or dataset.get("dataset_version") != STUDY_ID
        or dataset.get("study_status") != "REGISTERED_NOT_EXECUTED"
    ):
        raise SystemExit(
            "The registered Gate D correction dataset is missing, modified, or already executed."
        )
    cases = dataset.get("cases")
    if not isinstance(cases, list) or tuple(item.get("id") for item in cases) != EXPECTED_CASE_IDS:
        raise SystemExit(
            "Correction retest must contain exactly parent cases 03 and 04 in frozen order."
        )
    protocol = dataset.get("model_protocol", {})
    expected_protocol = {
        "provider": "DEEPSEEK_API",
        "model": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "provider_retries": 0,
        "max_output_tokens": 900,
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD),
        "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "phase_budget_cap_usd": str(PHASE_CAP_USD),
        "max_reflection_rounds": 2,
        "batch_id": BATCH_ID,
    }
    if any(protocol.get(key) != value for key, value in expected_protocol.items()):
        raise SystemExit(
            "Correction dataset budget/provider settings differ from the frozen runner."
        )
    source_sha, dirty = _git_state()
    if dirty:
        raise SystemExit(
            "Live correction retest requires committed source, dataset, and preregistration."
        )
    output_path = OUTPUT_PATH.resolve()
    csv_path = output_path.with_suffix(".csv")
    if output_path.exists() or csv_path.exists():
        raise SystemExit("Refusing to overwrite existing Gate D correction evidence.")
    preflight = _preflight(dataset)
    _install_shared_runner_profile()
    run_settings = gate_d._run_settings(settings)
    bundle: dict[str, Any] = {
        "study_id": STUDY_ID,
        "study_status": "LIVE_EXECUTION_IN_PROGRESS",
        "analysis_status": "CORRECTION_RETEST_IN_PROGRESS",
        "parent_study_id": "reflection-repair-v1",
        "parent_batch_id": "voyagemind-v2.0-deepseek-gate-d-reflection-v2",
        "parent_cases_excluded_from_retest": [
            "reflection-excluded-city-01",
            "reflection-required-stop-02",
        ],
        "previous_gate_d_stops_preserved_separately": True,
        "uncalled_cases_only": True,
        "source_git_sha": source_sha,
        "worktree_dirty_at_start": dirty,
        "dataset_file": str(DATASET_PATH.relative_to(REPO_ROOT)),
        "dataset_version": dataset["dataset_version"],
        "dataset_sha256": digest,
        "prompt_version": gate_d.PROMPT_VERSION,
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
        "maximum_output_tokens": 900,
        "maximum_reflection_rounds": 2,
        "maximum_model_calls": 6,
        "preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "case_records": [],
        "stopping_reason": None,
    }
    gate_d._write_json(output_path, bundle)
    stopped = False
    for index, case in enumerate(cases):
        if stopped:
            bundle["case_records"].append(
                {
                    "scenario_id": case["id"],
                    "run_status": "blocked",
                    "outcome_status": "BLOCKED",
                    "reason": bundle["stopping_reason"],
                    "arms": {},
                }
            )
            continue
        known_run_ids = _run_ids_for_batch()
        try:
            record, should_stop = gate_d._run_case(case, run_settings)
        except (ModelBudgetError, StructuredPlanOutputError) as exc:
            record = _recover_case_after_exception(case, known_run_ids, exc)
            should_stop = True
        except (
            Exception
        ) as exc:  # Stop immediately; never retry an unexpected failure after a possible paid call.
            record = _recover_case_after_exception(case, known_run_ids, exc)
            should_stop = True
        bundle["case_records"].append(record)
        totals = _totals(bundle["case_records"])
        bundle.update(
            {
                key: totals[key]
                for key in (
                    "estimated_cost_usd",
                    "reserved_cost_usd",
                    "unknown_cost_usd",
                    "model_calls",
                    "model_calls_with_provider_identifiers",
                    "input_tokens",
                    "output_tokens",
                )
            }
        )
        bundle["remaining_batch_budget_usd"] = str(
            max(
                Decimal("0"),
                BATCH_CAP_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
        bundle["remaining_phase_budget_usd"] = str(
            max(
                Decimal("0"),
                PHASE_CAP_USD
                - PRIOR_GATE_D_ACTUAL_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
        bundle["remaining_authorized_estimate_usd"] = str(
            max(
                Decimal("0"),
                AUTHORIZED_LIMIT_USD
                - PRIOR_CUMULATIVE_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
        if should_stop:
            stopped = True
            bundle["stopping_reason"] = (
                "Stopped after a provider, structured-output, harness, budget, unknown/reserved-cost, or integrity error. No retry was made."
            )
        bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
        gate_d._write_json(output_path, bundle)
        if index < len(cases) - 1 and (
            Decimal(totals["estimated_cost_usd"])
            + Decimal(totals["reserved_cost_usd"])
            + Decimal(totals["unknown_cost_usd"])
            >= BATCH_CAP_USD
        ):
            stopped = True
            bundle["stopping_reason"] = (
                "Stopped before the next case because the frozen batch cap was reached. No retry was made."
            )
    bundle["study_status"] = "PARTIAL_STOPPED" if stopped else "COMPLETED"
    bundle["analysis_status"] = (
        "CORRECTION_RETEST_PARTIAL_STOPPED" if stopped else "CORRECTION_RETEST_COMPLETED"
    )
    bundle["study_summary"] = gate_d._study_summary(bundle["case_records"])
    try:
        postflight, _balance = gate_d._read_balance(settings, required_cushion_usd=Decimal("0"))
        bundle["postflight_balance_check"] = {**postflight, "balance_amount_persisted": False}
    except Exception as exc:
        bundle["postflight_balance_check"] = {
            "checked": False,
            "error_type": exc.__class__.__name__,
            "balance_amount_persisted": False,
            "workbench_accessed": False,
        }
    database_after = _database_batch_snapshot()
    bundle["database_batch_ledger_after"] = database_after
    case_totals = _totals(bundle["case_records"])
    totals = case_totals
    database_matches = bool(
        database_after.get("exists")
        and database_after.get("attempt_count") == totals["model_calls"]
        and Decimal(database_after.get("estimated_cost_usd", "-1"))
        == Decimal(totals["estimated_cost_usd"])
        and Decimal(database_after.get("reserved_cost_usd", "-1"))
        == Decimal(totals["reserved_cost_usd"])
        and Decimal(database_after.get("unknown_cost_usd", "-1"))
        == Decimal(totals["unknown_cost_usd"])
        and database_after.get("input_tokens") == totals["input_tokens"]
        and database_after.get("output_tokens") == totals["output_tokens"]
        and database_after.get("model_calls_with_provider_identifiers")
        == totals["model_calls_with_provider_identifiers"]
        and not any(
            status in {"RESERVED", "UNKNOWN"}
            for status in database_after.get("attempt_status_counts", {})
        )
    )
    bundle["database_result_reconciliation"] = (
        "MATCHED" if database_matches else "MISMATCH_OR_PENDING_USAGE"
    )
    if database_after.get("exists"):
        if not database_matches:
            bundle["case_recorded_totals_before_database_reconciliation"] = case_totals
        totals = {
            "estimated_cost_usd": str(database_after.get("estimated_cost_usd", "0")),
            "reserved_cost_usd": str(database_after.get("reserved_cost_usd", "0")),
            "unknown_cost_usd": str(database_after.get("unknown_cost_usd", "0")),
            "model_calls": int(database_after.get("attempt_count", 0)),
            "model_calls_with_provider_identifiers": int(
                database_after.get("model_calls_with_provider_identifiers", 0)
            ),
            "input_tokens": int(database_after.get("input_tokens", 0)),
            "output_tokens": int(database_after.get("output_tokens", 0)),
        }
        bundle.update(totals)
        bundle["remaining_batch_budget_usd"] = str(
            max(
                Decimal("0"),
                BATCH_CAP_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
        bundle["remaining_phase_budget_usd"] = str(
            max(
                Decimal("0"),
                PHASE_CAP_USD
                - PRIOR_GATE_D_ACTUAL_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
        bundle["remaining_authorized_estimate_usd"] = str(
            max(
                Decimal("0"),
                AUTHORIZED_LIMIT_USD
                - PRIOR_CUMULATIVE_USD
                - Decimal(totals["estimated_cost_usd"])
                - Decimal(totals["reserved_cost_usd"])
                - Decimal(totals["unknown_cost_usd"]),
            )
        )
    bundle["billing_reconciliation"] = (
        "TOKEN_USAGE_ESTIMATE_ONLY; PROVIDER TRANSACTION STATEMENT NOT AVAILABLE"
    )
    bundle["csv_evidence_file"] = str(csv_path)
    gate_d._write_csv(csv_path, bundle["case_records"])
    bundle["csv_evidence_sha256"] = _sha256(csv_path)
    if not database_matches:
        bundle["study_status"] = "PARTIAL_STOPPED_RECONCILIATION_MISMATCH"
        bundle["analysis_status"] = "CORRECTION_RETEST_RECONCILIATION_FAILED"
        bundle["stopping_reason"] = (
            "Post-run database totals did not reconcile to the evidence bundle; no more model calls were made."
        )
    gate_d._write_json(output_path, bundle)
    _update_ledger(bundle, output_path, csv_path, source_sha)
    print(
        json.dumps(
            {
                "study_id": STUDY_ID,
                "study_status": bundle["study_status"],
                "analysis_status": bundle["analysis_status"],
                "task_count": len(bundle["case_records"]),
                "model_calls": totals["model_calls"],
                "estimated_cost_usd": totals["estimated_cost_usd"],
                "reserved_cost_usd": totals["reserved_cost_usd"],
                "unknown_cost_usd": totals["unknown_cost_usd"],
                "database_result_reconciliation": bundle["database_result_reconciliation"],
                "result_sha256": _sha256(output_path),
                "workbench_accessed": False,
                "balance_amount_printed": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
