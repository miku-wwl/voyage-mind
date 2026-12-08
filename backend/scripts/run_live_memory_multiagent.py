from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import time
import traceback
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import select

from app.agent.budget import CAMPAIGN_ID, _sanitize_response_value
from app.agent.multi_agent import run_multi_agent_pattern
from app.agent.provider import StructuredPlanOutputError, invoke_live_structured, propose_live_plan
from app.agent.usage_ledger import verify_usage_ledger_chain
from app.config.settings import Settings, live_provider_configuration_blockers, settings
from app.domain.schemas import TripItinerary, TripRequest
from app.evaluation.gate_e_protocols import (
    MAX_OUTPUT_TOKENS,
    PER_RUN_CAP_USD,
    REGISTRY_PATH,
    REPO_ROOT,
    GateEProtocolError,
    RegisteredGateEProtocol,
    evaluate_gate_e_preflight,
    load_registered_protocol,
)
from app.evaluation.planning_strategies import evaluate_direct_proposal, evaluate_solver_itinerary
from app.memory.context import build_context_preview
from app.memory.embeddings import MODEL_DIMENSIONS, MODEL_ID, MODEL_REVISION, embed_texts
from app.persistence.db import SessionLocal, engine
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelBudgetBatch,
    ModelBudgetCampaign,
    ModelCallAttempt,
    ModelUsageLedgerEvent,
    Trip,
    TripRevision,
)
from app.planning.optimizer import optimize_itinerary
from app.tools.simulated_environment import CITY_POINTS
from scripts.run_live_memory_multiagent_gate_e import (
    MemoryAgentDecision,
    _db_trip_request,
    _fixture_request,
    _memory_retrieval_metrics,
)
from scripts.run_live_planning_comparison import (
    _balance_check,
    _finish_run,
    _model_catalog_check,
    _model_evidence,
)

LEDGER_PATH = REPO_ROOT / "research" / "results" / "v1.1.0" / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
COST_RECONCILIATION_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.1.0"
    / "closure-2026-12-08"
    / "COST_RECONCILIATION.json"
)
CONTEXT_FIXTURE_PATH = (
    REPO_ROOT / "backend" / "app" / "memory" / "datasets" / "memory-context-v1.json"
)
CONTEXT_FIXTURE_SHA256 = "36c8057957d7cc8094278ebfbfc8c4df93faf99d5b223014531542bcfe567a66"
MODEL_ONNX_SHA256 = "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5"
GATE_E_BATCH_PREFIX = "voyagemind-v2.0-deepseek-gate-e-memory-multiagent"
CAMPAIGN_CAP_USD = Decimal("1.000000")
PRICE_INPUT = Decimal("0.30")
PRICE_OUTPUT = Decimal("1.20")
_EXCEPTION_AUTHORIZATION = re.compile(
    r"(?i)(\bauthorization\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|Bearer\s+\S+|\S+)"
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a registered, budget-capped Gate E study.")
    parser.add_argument(
        "--protocol", required=True, help="Registered protocol ID, such as GATE_E_V6_DEVELOPMENT."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--prepare",
        action="store_true",
        help="Run read-only registry, DB, API, and balance preflight.",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="Execute the registered protocol once after preflight.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional new output path; the registered default is recommended.",
    )
    return parser.parse_args()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalized_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _git_normalized_sha256(revision: str, repository_path: str) -> str:
    result = subprocess.run(
        ["git", "show", f"{revision}:{repository_path}"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )
    return hashlib.sha256(result.stdout.replace(b"\r\n", b"\n")).hexdigest()


def _artifact_introduction_commit(artifact_path: Path) -> str:
    repository_path = artifact_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    result = subprocess.run(
        ["git", "log", "--all", "--diff-filter=A", "--format=%H", "--", repository_path],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    commits = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not commits:
        raise RuntimeError("Gate E qualification evidence has no recorded Git introduction commit.")
    return commits[-1]


def _atomic_write(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    temp.replace(path)


def _exception_evidence(exc: Exception) -> dict[str, Any]:
    raw_trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    raw_message = str(exc)
    scrubbed = {
        "message": _EXCEPTION_AUTHORIZATION.sub(r'\1"[REDACTED]"', raw_message),
        "traceback": _EXCEPTION_AUTHORIZATION.sub(r'\1"[REDACTED]"', raw_trace),
    }
    sanitized = _sanitize_response_value(scrubbed)
    safe_trace = str(sanitized["traceback"])
    return {
        "exception_type": exc.__class__.__name__,
        "message": str(sanitized["message"])[:1000],
        "traceback_sha256": hashlib.sha256(safe_trace.encode("utf-8")).hexdigest(),
        "traceback_excerpt": safe_trace[-6000:],
        "secret_scrubbed": True,
    }


def _persist_multiagent_event(
    run_id: UUID, event_type: str, node: str, message: str, data: Mapping[str, Any]
) -> None:
    safe_data = _sanitize_response_value(dict(data))
    with SessionLocal() as session:
        session.add(
            AgentEvent(
                run_id=run_id,
                event_type=event_type[:80],
                node=node[:80],
                message=message[:1000],
                data_json=safe_data,
            )
        )
        session.commit()


def _database_guard() -> str:
    if not os.environ.get("VOYAGEMIND_DATABASE_URL"):
        raise RuntimeError(
            "An explicit isolated VOYAGEMIND_DATABASE_URL is required; the default project database is not accepted."
        )
    url = engine.url
    database = str(url.database or "")
    if (
        url.host not in {"127.0.0.1", "localhost"}
        or not database
        or database.casefold() == "voyagemind"
    ):
        raise RuntimeError(
            "Gate E writes require an explicitly selected local isolated research database."
        )
    return database


def _git_state() -> tuple[str, bool]:
    sha = subprocess.run(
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
    return sha, dirty


def _settings_for_protocol(protocol: Mapping[str, Any]) -> Settings:
    if not settings.deepseek_api_key:
        raise RuntimeError(
            "DeepSeek API credential is not configured; its value is never displayed."
        )
    if settings.model_provider != "DEEPSEEK_API":
        raise RuntimeError("The process-local provider must be DEEPSEEK_API for Gate E execution.")
    if settings.api_base not in {None, "https://api.deepseek.com"}:
        raise RuntimeError("The configured endpoint is not the official DeepSeek API base URL.")
    model = protocol["model_protocol"]
    batch_cap = Decimal(str(protocol["batch_cap_usd"]))
    configured = settings.model_copy(
        update={
            "model_mode": "LIVE_MODEL",
            "model_provider": "DEEPSEEK_API",
            "model_name": str(protocol["model"]),
            "api_base": str(protocol["endpoint"]),
            "model_input_usd_per_million_tokens": Decimal(
                str(model["input_usd_per_million_tokens"])
            ),
            "model_output_usd_per_million_tokens": Decimal(
                str(model["output_usd_per_million_tokens"])
            ),
            "model_pricing_version": str(protocol["pricing_version"]),
            "max_cost_usd": PER_RUN_CAP_USD,
            "max_batch_cost_usd": batch_cap,
            "budget_batch_id": str(protocol["batch_id"]),
            "max_output_tokens": min(int(protocol["output_token_limit"]), MAX_OUTPUT_TOKENS),
            "timeout_seconds": 30,
            "max_tool_calls": 3,
            "max_steps": 3,
            "embedding_model_path": settings.embedding_model_path
            or (REPO_ROOT / "work" / "voyagemind-minilm-snapshot"),
        }
    )
    blockers = live_provider_configuration_blockers(configured)
    if blockers:
        raise RuntimeError("DeepSeek live configuration is incomplete: " + " ".join(blockers))
    if (
        configured.model_name != "deepseek-flash"
        or configured.api_base != "https://api.deepseek.com"
    ):
        raise RuntimeError(
            "Protocol model or endpoint does not match the validated official DeepSeek API."
        )
    if (
        configured.model_input_usd_per_million_tokens != PRICE_INPUT
        or configured.model_output_usd_per_million_tokens != PRICE_OUTPUT
    ):
        raise RuntimeError(
            "Protocol price card differs from the current conservative official price card."
        )
    if configured.embedding_model_path is None:
        raise RuntimeError("The pinned local embedding model path is not configured.")
    model_file = configured.embedding_model_path / "model.onnx"
    if not model_file.is_file() or _sha256(model_file) != MODEL_ONNX_SHA256:
        raise RuntimeError("Pinned local ONNX model is absent or has an unexpected checksum.")
    vectors = embed_texts(
        ["quiet gardens", "a current public transit request"],
        model_path=configured.embedding_model_path,
    )
    if len(vectors) != 2 or any(len(vector) != MODEL_DIMENSIONS for vector in vectors):
        raise RuntimeError("Pinned local embedding model failed its CPU-only smoke check.")
    if (
        MODEL_ID != "sentence-transformers/all-MiniLM-L6-v2"
        or MODEL_REVISION != "d13954661f83248295ba75c1ed411eef3b7b936e"
    ):
        raise RuntimeError(
            "The locally pinned embedding model identity differs from the registered study."
        )
    if _normalized_sha256(CONTEXT_FIXTURE_PATH) != CONTEXT_FIXTURE_SHA256:
        raise RuntimeError("The registered context fixture changed after the study was frozen.")
    return configured


def _database_usage() -> dict[str, Any]:
    with SessionLocal() as session:
        campaign = session.get(ModelBudgetCampaign, (CAMPAIGN_ID, "DEEPSEEK_API"))
        if campaign is None:
            raise RuntimeError("The selected database has no authorized DeepSeek project campaign.")
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.provider == "DEEPSEEK_API")
        ).all()
        batches = session.scalars(select(ModelBudgetBatch)).all()
    if campaign.reconciliation_status != "READY":
        raise RuntimeError("The DeepSeek project campaign is not reconciled and READY.")
    if not verify_usage_ledger_chain(events):
        raise RuntimeError("The selected database DeepSeek usage hash chain failed verification.")
    event_estimate = sum((Decimal(item.estimated_delta_usd or 0) for item in events), Decimal("0"))
    event_reserved = sum((Decimal(item.reserved_delta_usd or 0) for item in events), Decimal("0"))
    event_unknown = sum((Decimal(item.unknown_delta_usd or 0) for item in events), Decimal("0"))
    campaign_estimate = Decimal(campaign.estimated_cost_usd or 0)
    campaign_reserved = Decimal(campaign.reserved_cost_usd or 0)
    campaign_unknown = Decimal(campaign.unknown_cost_usd or 0)
    if (event_estimate, event_reserved, event_unknown) != (
        campaign_estimate,
        campaign_reserved,
        campaign_unknown,
    ):
        raise RuntimeError(
            "DeepSeek campaign totals do not match its verified hash-chained events."
        )
    gate_events = [
        item for item in events if str(item.batch_id or "").startswith(GATE_E_BATCH_PREFIX)
    ]
    gate_by_batch: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"estimated": Decimal("0"), "reserved": Decimal("0"), "unknown": Decimal("0")}
    )
    for event in gate_events:
        batch_id = str(event.batch_id)
        gate_by_batch[batch_id]["estimated"] += Decimal(event.estimated_delta_usd or 0)
        gate_by_batch[batch_id]["reserved"] += Decimal(event.reserved_delta_usd or 0)
        gate_by_batch[batch_id]["unknown"] += Decimal(event.unknown_delta_usd or 0)
    phase_held = sum(
        (
            values["estimated"] + max(Decimal("0"), values["reserved"]) + values["unknown"]
            for values in gate_by_batch.values()
        ),
        Decimal("0"),
    )
    batch_ids = {item.batch_id for item in batches}
    batch_ids.update(str(item.batch_id) for item in events if item.batch_id)
    return {
        "campaign_id": campaign.campaign_id,
        "campaign_provider": campaign.provider,
        "campaign_cap_usd": Decimal(campaign.cap_usd),
        "cumulative_estimate_usd": campaign_estimate,
        "cumulative_reserved_usd": campaign_reserved,
        "cumulative_unknown_usd": campaign_unknown,
        "cumulative_input_tokens": int(campaign.input_tokens or 0),
        "cumulative_output_tokens": int(campaign.output_tokens or 0),
        "ledger_event_count": len(events),
        "ledger_chain_valid": True,
        "event_attempt_count": len(attempts),
        "phase_held_usd": phase_held,
        "gate_e_batch_costs": {
            key: {
                "estimated_usd": value["estimated"],
                "reserved_usd": value["reserved"],
                "unknown_usd": value["unknown"],
            }
            for key, value in gate_by_batch.items()
        },
        "existing_batch_ids": batch_ids,
        "has_reserved_or_unknown_attempts": any(
            item.status in {"RESERVED", "UNKNOWN"} for item in attempts
        ),
    }


def _verify_history_json(database: Mapping[str, Any]) -> dict[str, Any]:
    try:
        ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("The cumulative DeepSeek usage ledger JSON is unreadable.") from exc
    try:
        reconciliation = json.loads(COST_RECONCILIATION_PATH.read_text(encoding="utf-8"))[
            "deepseek"
        ]
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise RuntimeError(
            "The current cumulative DeepSeek closure evidence is unreadable."
        ) from exc
    ledger_estimate = Decimal(
        str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "0"))
    )
    closure_increment = Decimal(str(reconciliation.get("closure_estimated_new_cost_usd", "0")))
    historical_estimate = Decimal(str(reconciliation.get("cumulative_estimated_cost_usd", "0")))
    reserved = Decimal(str(reconciliation.get("reserved_usd", "0")))
    unknown = Decimal(str(reconciliation.get("unknown_usd", "0")))
    if ledger_estimate < historical_estimate and ledger_estimate + closure_increment != historical_estimate:
        raise RuntimeError(
            "The cumulative usage ledger and historical closure snapshot do not reconcile."
        )
    if Decimal(database["cumulative_estimate_usd"]) < historical_estimate:
        raise RuntimeError(
            "The verified PostgreSQL campaign is below its historical closure reconciliation."
        )
    if reconciliation.get("ledger_chain_valid") is not True:
        raise RuntimeError(
            "Closure reconciliation evidence does not confirm a valid ledger hash chain."
        )
    historical_event_count = int(reconciliation.get("ledger_event_count", -1))
    if historical_event_count > int(database["ledger_event_count"]):
        raise RuntimeError(
            "The current database ledger has fewer events than the historical closure snapshot."
        )
    if Decimal(database["cumulative_estimate_usd"]) == historical_estimate and (
        historical_event_count != int(database["ledger_event_count"])
    ):
        raise RuntimeError(
            "The unchanged historical campaign estimate has a different ledger event count."
        )
    if reserved != 0 or unknown != 0:
        raise RuntimeError("Historical closure evidence contains reserved or unknown cost.")

    current_ledger_matches_database = ledger_estimate == Decimal(
        database["cumulative_estimate_usd"]
    )
    if not current_ledger_matches_database and Decimal(
        database["cumulative_estimate_usd"]
    ) != historical_estimate:
        raise RuntimeError(
            "The current cumulative usage JSON is stale after a newer campaign settlement."
        )
    if not current_ledger_matches_database and (reserved, unknown) != (
        database["cumulative_reserved_usd"], database["cumulative_unknown_usd"]
    ):
        raise RuntimeError(
            "Historical closure reservation totals differ from the current campaign ledger."
        )
    history_batch_totals: dict[str, Decimal] = {}
    for row in ledger.get("additional_batches", []):
        if str(row.get("batch_id", "")).startswith(GATE_E_BATCH_PREFIX):
            history_batch_totals[str(row["batch_id"])] = (
                Decimal(str(row.get("estimated_cost_usd", "0")))
                + Decimal(str(row.get("reserved_cost_usd", "0")))
                + Decimal(str(row.get("unknown_cost_usd", "0")))
            )
    db_batch_totals = {
        batch_id: values["estimated_usd"]
        + max(Decimal("0"), values["reserved_usd"])
        + values["unknown_usd"]
        for batch_id, values in database["gate_e_batch_costs"].items()
    }
    if history_batch_totals != db_batch_totals:
        raise RuntimeError(
            "Gate E batch history JSON does not reconcile to the verified PostgreSQL event ledger."
        )
    registered_new_batch_ids: set[str] = set()
    for protocol_id, registry_entry in json.loads(
        REGISTRY_PATH.read_text(encoding="utf-8")
    ).get("protocols", {}).items():
        if int(registry_entry.get("protocol_version", 0)) >= 6:
            registered_new_batch_ids.add(load_registered_protocol(protocol_id).protocol["batch_id"])
    new_gate_rows = [
        row
        for row in ledger.get("additional_batches", [])
        if str(row.get("batch_id")) in registered_new_batch_ids
    ]
    new_gate_batch_ids = {str(row.get("batch_id")) for row in new_gate_rows}
    post_closure_rows = _post_closure_increment_rows(ledger)
    if new_gate_batch_ids.intersection(str(row.get("batch_id")) for row in post_closure_rows):
        raise RuntimeError("A post-closure batch is already counted in the registered Gate E totals.")
    for row in post_closure_rows:
        if Decimal(str(row.get("reserved_cost_usd", "0"))) or Decimal(
            str(row.get("unknown_cost_usd", "0"))
        ):
            raise RuntimeError("A post-closure DeepSeek batch has reserved or unknown usage.")
        for file_key, hash_key in (("result_file", "result_sha256"), ("csv_file", "csv_sha256")):
            filename, expected_hash = row.get(file_key), row.get(hash_key)
            if not isinstance(filename, str) or not isinstance(expected_hash, str):
                raise RuntimeError("A post-closure batch omits a result filename or SHA-256.")
            path = (REPO_ROOT / "research" / "results" / "v1.1.0" / filename).resolve()
            if (
                path.parent != (REPO_ROOT / "research" / "results" / "v1.1.0").resolve()
                or not path.is_file()
                or _sha256(path) != expected_hash
            ):
                raise RuntimeError("A post-closure result file is missing or hash-mismatched.")
    cumulative_new_rows = [*new_gate_rows, *post_closure_rows]
    new_research_estimate = sum(
        (
            Decimal(str(row.get("estimated_cost_usd", "0")))
            + Decimal(str(row.get("reserved_cost_usd", "0")))
            + Decimal(str(row.get("unknown_cost_usd", "0")))
            for row in cumulative_new_rows
        ),
        Decimal("0"),
    )
    expected_model_calls = int(reconciliation.get("cumulative_model_calls", 0)) + sum(
        int(row.get("attempt_count", 0)) for row in cumulative_new_rows
    )
    expected_input_tokens = int(reconciliation.get("cumulative_input_tokens", 0)) + sum(
        int(row.get("input_tokens", 0)) for row in cumulative_new_rows
    )
    expected_output_tokens = int(reconciliation.get("cumulative_output_tokens", 0)) + sum(
        int(row.get("output_tokens", 0)) for row in cumulative_new_rows
    )
    if (
        Decimal(database["cumulative_estimate_usd"])
        != historical_estimate + new_research_estimate
        or Decimal(database["cumulative_reserved_usd"]) != 0
        or Decimal(database["cumulative_unknown_usd"]) != 0
        or int(database["cumulative_input_tokens"]) != expected_input_tokens
        or int(database["cumulative_output_tokens"]) != expected_output_tokens
    ):
        raise RuntimeError(
            "Current campaign totals do not reconcile from the historical closure plus registered post-closure batches."
        )
    if current_ledger_matches_database and (
        int(ledger.get("cumulative_model_calls", -1)) != expected_model_calls
        or int(ledger.get("cumulative_input_tokens", -1)) != expected_input_tokens
        or int(ledger.get("cumulative_output_tokens", -1)) != expected_output_tokens
    ):
        raise RuntimeError(
            "The updated cumulative usage JSON does not match the historical closure plus registered post-closure batches."
        )
    return {
        "cumulative_model_calls": expected_model_calls,
        "cumulative_estimate_usd": str(database["cumulative_estimate_usd"]),
        "cumulative_input_tokens": int(database["cumulative_input_tokens"]),
        "cumulative_output_tokens": int(database["cumulative_output_tokens"]),
        "cumulative_history_source": (
            "verified PostgreSQL campaign ledger + cumulative usage JSON; "
            "closure-2026-12-08/COST_RECONCILIATION.json anchors the historical snapshot"
        ),
        "historical_closure_estimate_usd": str(historical_estimate),
        "historical_closure_event_count": historical_event_count,
        "cumulative_json_matches_current_campaign": current_ledger_matches_database,
        "historical_gate_e_batch_count": len(history_batch_totals),
        "gate_e_batch_history_reconciled": True,
        "automatic_top_up_setting": ledger.get(
            "automatic_top_up_setting", "UNKNOWN_READ_ONLY_API_DOES_NOT_EXPOSE"
        ),
    }


def _post_closure_increment_rows(ledger: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return research batches explicitly recorded after the frozen closure snapshot."""
    rows = ledger.get("additional_batches", [])
    if not isinstance(rows, list):
        raise RuntimeError("The cumulative usage ledger batch list is malformed.")
    selected = [
        row
        for row in rows
        if isinstance(row, Mapping) and row.get("post_closure_increment") is True
    ]
    identifiers = [str(row.get("batch_id", "")) for row in selected]
    if any(not identifier for identifier in identifiers) or len(identifiers) != len(set(identifiers)):
        raise RuntimeError("Post-closure batch identifiers are missing or duplicated.")
    return selected


def _verify_development_qualification(protocol: Mapping[str, Any]) -> dict[str, Any]:
    qualification = protocol.get("development_qualification")
    if not isinstance(qualification, Mapping):
        raise RuntimeError("Gate E validation protocol omitted its development qualification.")
    artifact_path = REPO_ROOT / str(qualification["artifact_path"])
    source_path = REPO_ROOT / str(qualification["source_result_path"])
    try:
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        source_result = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gate E development qualification evidence is unreadable.") from exc
    development = load_registered_protocol("GATE_E_V6_DEVELOPMENT")
    if (
        source_path.resolve()
        != (REPO_ROOT / str(development.protocol["execution_output"])).resolve()
        or source_result.get("protocol_sha256") != development.protocol_sha256
        or source_result.get("study_status") != "COMPLETED"
        or artifact.get("source_result_sha256_normalized") != _normalized_sha256(source_path)
        or artifact.get("source_protocol_sha256") != development.protocol_sha256
    ):
        raise RuntimeError("Gate E development qualification does not match the completed V6 result.")
    if artifact.get("status") not in {
        "OFFLINE_QUALIFIED_FOR_V7_BOUNDED_VALIDATION",
        "OFFLINE_REQUALIFIED_AFTER_V7_BUDGET_ENFORCEMENT",
    }:
        raise RuntimeError("Gate E offline development qualification did not pass.")
    tests = artifact.get("tests", {})
    required_tests = set(qualification.get("required_test_ids", []))
    if (
        tests.get("status") != "PASS"
        or not required_tests.issubset(set(tests.get("test_ids", [])))
        or tests.get("ruff") != "PASS"
        or tests.get("compileall") != "PASS"
    ):
        raise RuntimeError("Gate E development qualification is missing required passing tests.")
    expected_paths = set(str(path) for path in qualification.get("implementation_paths", []))
    recorded_hashes = artifact.get("implementation_sha256_normalized", {})
    if set(recorded_hashes) != expected_paths:
        raise RuntimeError("Gate E qualification source path set differs from the protocol.")
    source_snapshot_commit = _artifact_introduction_commit(artifact_path)
    artifact_repository_path = artifact_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    if _git_normalized_sha256(source_snapshot_commit, artifact_repository_path) != _normalized_sha256(
        artifact_path
    ):
        raise RuntimeError("Gate E qualification evidence differs from its introduction commit.")
    for path, digest in recorded_hashes.items():
        if _git_normalized_sha256(source_snapshot_commit, path) != digest:
            raise RuntimeError("Gate E qualification source checksum differs from its frozen Git snapshot.")
    root_cause = artifact.get("v6_supervisor_failure_diagnosis", {})
    if (
        root_cause.get("status") != "CONFIRMED_FROM_PERSISTED_RESPONSE_EVIDENCE"
        or root_cause.get("required_key") != "worker_role"
        or root_cause.get("observed_instead") != "role"
        or root_cause.get("v6_result_replayed_or_rewritten") is not False
    ):
        raise RuntimeError("Gate E qualification does not document the V6 failure and repair boundary.")
    return {
        "status": artifact["status"],
        "artifact_sha256_normalized": _normalized_sha256(artifact_path),
        "source_result_sha256_normalized": _normalized_sha256(source_path),
        "repair_source_sha256_normalized": recorded_hashes,
        "qualification_source_git_sha": source_snapshot_commit,
        "required_tests": sorted(required_tests),
    }


def _prepare(
    protocol: RegisteredGateEProtocol, configured: Settings, *, output_path: Path
) -> dict[str, Any]:
    database_name = _database_guard()
    source_sha, dirty = _git_state()
    database = _database_usage()
    history = _verify_history_json(database)
    dependency_results: dict[str, dict[str, Any]] = {}
    for dependency_id in protocol.protocol.get("depends_on", []):
        dependency = load_registered_protocol(str(dependency_id))
        dependency_output = REPO_ROOT / str(dependency.protocol["execution_output"])
        if not dependency_output.is_file():
            raise RuntimeError(f"Gate E dependency result is missing: {dependency_id}.")
        dependency_result = json.loads(dependency_output.read_text(encoding="utf-8"))
        if (
            dependency_result.get("protocol_sha256") != dependency.protocol_sha256
            or dependency_result.get("study_status") != "COMPLETED"
        ):
            raise RuntimeError(f"Gate E dependency did not complete cleanly: {dependency_id}.")
        dependency_results[str(dependency_id)] = {
            "study_status": dependency_result.get("study_status"),
            "result_sha256": _sha256(dependency_output),
        }
    if protocol.protocol.get("development_qualification"):
        dependency_results["offline_development_qualification"] = (
            _verify_development_qualification(protocol.protocol)
        )
    catalog = _model_catalog_check(configured)
    balance, balance_equivalent = _balance_check(
        configured, batch_cap_usd=Decimal(str(protocol.protocol["batch_cap_usd"]))
    )
    batch_exists = str(protocol.protocol["batch_id"]) in database["existing_batch_ids"]
    output_exists = output_path.exists() or output_path.with_suffix(".csv").exists()
    decision = evaluate_gate_e_preflight(
        protocol.protocol,
        cumulative_estimate_usd=database["cumulative_estimate_usd"],
        cumulative_reserved_usd=database["cumulative_reserved_usd"],
        cumulative_unknown_usd=database["cumulative_unknown_usd"],
        phase_held_usd=database["phase_held_usd"],
        available_balance_usd_equivalent=balance_equivalent,
        batch_already_exists=batch_exists,
        output_already_exists=output_exists,
    )
    feasibility: list[dict[str, Any]] = []
    for case in protocol.dataset.get("multiagent_scenarios", []):
        request = TripRequest.model_validate(case["request"])
        witness = optimize_itinerary(request, list(case["candidate_city_ids"]))
        score = evaluate_solver_itinerary(request, witness, str(case["expected_outcome"]))
        feasibility.append(
            {
                "scenario_id": case["id"],
                "solver_outcome": witness.solver_outcome,
                "solver_status": witness.solver_status,
                "task_success": score["task_success"],
                "hard_constraint_violations": score["hard_constraint_violations"],
            }
        )
    result = {
        "preflight": "PASS" if decision["passed"] else "BLOCKED",
        "protocol_id": protocol.protocol_id,
        "study_id": protocol.protocol["study_id"],
        "batch_id": protocol.protocol["batch_id"],
        "protocol_sha256": protocol.protocol_sha256,
        "dataset_sha256": protocol.dataset_sha256,
        "source_git_sha": source_sha,
        "worktree_dirty": dirty,
        "database_name": database_name,
        "provider": "DEEPSEEK_API",
        "model": protocol.protocol["model"],
        "official_model_catalog": catalog,
        "official_read_only_balance": {**balance, "balance_amount_persisted": False},
        "balance_amount_printed": False,
        "cumulative_usage": {
            "estimated_usd": str(database["cumulative_estimate_usd"]),
            "reserved_usd": str(database["cumulative_reserved_usd"]),
            "unknown_usd": str(database["cumulative_unknown_usd"]),
            "model_calls": history["cumulative_model_calls"],
            "ledger_events": database["ledger_event_count"],
            "chain_valid": database["ledger_chain_valid"],
        },
        "historical_usage_json": history,
        "dependency_results": dependency_results,
        "gate_e_phase_held_usd": str(database["phase_held_usd"]),
        "budget_decision": decision,
        "offline_feasibility_witnesses": feasibility,
        "provider_retries": 0,
        "deepseek_workbench_accessed": False,
        "account_console_accessed": False,
        "top_up_or_payment_setting_changed": False,
    }
    if not decision["passed"]:
        raise RuntimeError("Gate E protocol preflight blocked: " + ",".join(decision["blockers"]))
    if any(item["task_success"] is not True for item in feasibility):
        raise RuntimeError(
            "At least one new Gate E validation scenario lacks a feasible offline solver witness."
        )
    return result


def _claim_formal_batch(
    registered: RegisteredGateEProtocol, preflight: Mapping[str, Any]
) -> None:
    """Atomically claim a one-shot registered batch before any provider request."""
    protocol = registered.protocol
    batch_id = str(protocol["batch_id"])
    with SessionLocal() as session:
        with session.begin():
            campaign = session.scalar(
                select(ModelBudgetCampaign)
                .where(
                    ModelBudgetCampaign.campaign_id == CAMPAIGN_ID,
                    ModelBudgetCampaign.provider == "DEEPSEEK_API",
                )
                .with_for_update()
            )
            if campaign is None or campaign.reconciliation_status != "READY":
                raise RuntimeError("Gate E batch claim requires a reconciled READY campaign.")
            if Decimal(campaign.reserved_cost_usd or 0) != 0 or Decimal(
                campaign.unknown_cost_usd or 0
            ) != 0:
                raise RuntimeError("Gate E batch claim found reserved or unknown campaign cost.")

            expected = preflight["cumulative_usage"]
            if Decimal(campaign.estimated_cost_usd or 0) != Decimal(
                str(expected["estimated_usd"])
            ):
                raise RuntimeError("Campaign spend changed after Gate E preflight; batch was not claimed.")

            existing = session.get(ModelBudgetBatch, batch_id)
            if existing is not None:
                raise RuntimeError("Refusing to claim a Gate E batch that already exists.")

            events = session.scalars(
                select(ModelUsageLedgerEvent)
                .where(
                    ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                    ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
                )
                .order_by(ModelUsageLedgerEvent.event_sequence)
            ).all()
            if not verify_usage_ledger_chain(events):
                raise RuntimeError("Gate E batch claim found an invalid campaign ledger chain.")
            event_estimate = sum(
                (Decimal(item.estimated_delta_usd or 0) for item in events), Decimal("0")
            )
            event_reserved = sum(
                (Decimal(item.reserved_delta_usd or 0) for item in events), Decimal("0")
            )
            event_unknown = sum(
                (Decimal(item.unknown_delta_usd or 0) for item in events), Decimal("0")
            )
            if (event_estimate, event_reserved, event_unknown) != (
                Decimal(campaign.estimated_cost_usd or 0),
                Decimal(campaign.reserved_cost_usd or 0),
                Decimal(campaign.unknown_cost_usd or 0),
            ):
                raise RuntimeError("Gate E batch claim found campaign totals that do not reconcile.")

            gate_by_batch: dict[str, dict[str, Decimal]] = defaultdict(
                lambda: {
                    "estimated": Decimal("0"),
                    "reserved": Decimal("0"),
                    "unknown": Decimal("0"),
                }
            )
            for event in events:
                event_batch = str(event.batch_id or "")
                if event_batch.startswith(GATE_E_BATCH_PREFIX):
                    gate_by_batch[event_batch]["estimated"] += Decimal(
                        event.estimated_delta_usd or 0
                    )
                    gate_by_batch[event_batch]["reserved"] += Decimal(
                        event.reserved_delta_usd or 0
                    )
                    gate_by_batch[event_batch]["unknown"] += Decimal(
                        event.unknown_delta_usd or 0
                    )
            phase_held = sum(
                (
                    row["estimated"]
                    + max(Decimal("0"), row["reserved"])
                    + row["unknown"]
                    for row in gate_by_batch.values()
                ),
                Decimal("0"),
            )
            if phase_held != Decimal(str(preflight["gate_e_phase_held_usd"])):
                raise RuntimeError("Gate E phase spend changed after preflight; batch was not claimed.")
            if phase_held + Decimal(str(protocol["batch_cap_usd"])) > Decimal(
                str(protocol["phase_cap_usd"])
            ):
                raise RuntimeError("Gate E phase cap no longer permits this batch.")
            if Decimal(campaign.estimated_cost_usd or 0) + Decimal(
                str(protocol["batch_cap_usd"])
            ) > Decimal(str(protocol["maximum_cumulative_authorized_estimate_usd"])):
                raise RuntimeError("Cumulative campaign cap no longer permits this batch.")

            session.add(
                ModelBudgetBatch(
                    batch_id=batch_id,
                    cap_usd=Decimal(str(protocol["batch_cap_usd"])),
                    reserved_cost_usd=Decimal("0"),
                    estimated_cost_usd=Decimal("0"),
                    unknown_cost_usd=Decimal("0"),
                    input_tokens=0,
                    output_tokens=0,
                    campaign_id=CAMPAIGN_ID,
                )
            )
            session.flush()


def _create_run(
    request: TripRequest,
    protocol: Mapping[str, Any],
    scenario_id: str,
    strategy_id: str,
    configured: Settings,
) -> tuple[UUID, UUID]:
    data = request.model_dump(mode="json")
    with SessionLocal() as session:
        trip = Trip(
            title=request.goal[:200],
            status="draft",
            archived=False,
            current_revision=1,
            request_json=data,
            itinerary_json=None,
        )
        session.add(trip)
        session.flush()
        session.add(
            TripRevision(
                trip_id=trip.id,
                revision_number=1,
                request_json=data,
                itinerary_json=None,
                reason=f"{protocol['study_id']}:{scenario_id}:{strategy_id}",
            )
        )
        run = AgentRun(
            trip_id=trip.id,
            trip_revision=1,
            strategy=strategy_id,
            status="running",
            tool_call_count=0,
            cancel_requested=False,
            started_at=datetime.now(timezone.utc),
            model_provider=configured.model_provider,
            model_name=configured.model_name,
            model_budget_cap_usd=PER_RUN_CAP_USD,
            budget_batch_id=str(protocol["batch_id"]),
        )
        session.add(run)
        session.flush()
        session.add(
            AgentEvent(
                run_id=run.id,
                event_type="run.started",
                node=str(protocol["study_id"]),
                message="Registered Gate E strategy run started.",
                data_json={
                    "study_id": protocol["study_id"],
                    "scenario_id": scenario_id,
                    "strategy_id": strategy_id,
                    "information_condition": "SYNTHETIC_MEMORY_AND_STATIC_OR_SIMULATED_TRAVEL",
                    "live_model": True,
                    "model_provider": configured.model_provider,
                    "model_name": configured.model_name,
                },
            )
        )
        session.commit()
        return run.id, trip.id


def _memory_metrics(
    case: Mapping[str, Any], decision: MemoryAgentDecision, preview: Mapping[str, Any]
) -> dict[str, Any]:
    current = case["current_request"]
    hard_constraint_match = (
        decision.destination.casefold() == str(current.get("destination", "")).casefold()
        and decision.currency == current.get("currency")
        and decision.budget_total_minor == current.get("budget_total_minor")
        and all(preview["preservation"].values())
    )
    if current.get("transportation") is not None:
        hard_constraint_match = (
            hard_constraint_match and decision.transportation == current["transportation"]
        )
    expected_transport = case.get("expected_transportation")
    clarification_match = None
    if expected_transport:
        clarification_match = decision.transportation == expected_transport
    if case.get("expected_clarification_required"):
        clarification_match = decision.clarification_required and decision.transportation in {
            "ask_user",
            "unspecified",
        }
    activity_match = None
    terms = [str(term).casefold() for term in case.get("expected_activity_terms", [])]
    retrieved = set(_memory_retrieval_metrics(preview, case)["retrieved_memory_ids"])
    expected_ids = set(case.get("expected_relevant_memory_ids", []))
    if (
        terms
        and case.get("preference_application_expected_when_retrieved")
        and retrieved.intersection(expected_ids)
    ):
        selected_text = " ".join(decision.selected_activities).casefold()
        activity_match = any(term in selected_text for term in terms)
    checks = [hard_constraint_match]
    if clarification_match is not None:
        checks.append(clarification_match)
    if activity_match is not None:
        checks.append(activity_match)
    return {
        "task_success": all(checks),
        "hard_constraint_match": hard_constraint_match,
        "explicit_transport_override_satisfied": clarification_match,
        "saved_activity_preference_satisfied": activity_match,
        "decision": decision.model_dump(mode="json"),
    }


def _run_memory_arm(
    case: Mapping[str, Any],
    memory_strategy: str,
    context_strategy: str,
    fixture: Mapping[str, Any],
    protocol: Mapping[str, Any],
    configured: Settings,
) -> dict[str, Any]:
    preview_request = _fixture_request(case, fixture).model_copy(
        update={"memory_strategy": memory_strategy, "context_strategy": context_strategy}
    )
    preview = build_context_preview(
        preview_request,
        list(case["memories"]),
        embedder=lambda texts: embed_texts(texts, model_path=configured.embedding_model_path),
    )
    trip_request = _db_trip_request(str(case["goal"]), case["current_request"])
    strategy_id = f"MEMORY_{memory_strategy}_{context_strategy}"
    run_id, trip_id = _create_run(trip_request, protocol, str(case["id"]), strategy_id, configured)
    record: dict[str, Any] = {
        "phase": "MEMORY_CONTEXT",
        "scenario_id": case["id"],
        "strategy_id": strategy_id,
        "memory_strategy": memory_strategy,
        "context_strategy": context_strategy,
        "run_id": str(run_id),
        "trip_id": str(trip_id),
        "data_mode": "SYNTHETIC_MEMORY_AND_CONTEXT_FIXTURE",
        "context_preview": preview,
    }
    decision: MemoryAgentDecision | None = None
    output_evidence: dict[str, Any] | None = None
    run_status = "completed"
    failure_type = None
    started = time.perf_counter()
    try:
        decision, output_evidence = invoke_live_structured(
            configured,
            MemoryAgentDecision,
            (
                "You are the VoyageMind memory-aware planning agent. Follow the current request and hard constraints. "
                "Apply only a retrieved, user-confirmed preference when it does not conflict with the current request "
                "or another memory. Current explicit instructions take precedence. Inferred or unconfirmed memories "
                "are informational only. Do not claim current prices, live availability, bookings, or purchases. "
                "Return one concise JSON decision matching the required schema; summary must be no more than 300 "
                "characters; do not emit hidden reasoning."
            ),
            {
                "goal": case["goal"],
                "current_request": case["current_request"],
                "context": preview["context"],
                "effective_preferences": preview["effective_preferences"],
                "memory_conflicts": preview["memory_conflicts"],
                "expected_output_schema": MemoryAgentDecision.model_json_schema(),
            },
            str(run_id),
            call_kind=f"memory_{memory_strategy.lower()}_{context_strategy.lower()}",
        )
    except StructuredPlanOutputError as exc:
        run_status, failure_type, output_evidence = "failed", exc.error_type, exc.evidence
        record["exception_evidence"] = _exception_evidence(exc)
    except Exception as exc:
        run_status, failure_type = "failed", exc.__class__.__name__
        record["exception_evidence"] = _exception_evidence(exc)
    latency_ms = int((time.perf_counter() - started) * 1000)
    evidence = _model_evidence(run_id)
    retrieval_metrics = _memory_retrieval_metrics(preview, case)
    decision_metrics = _memory_metrics(case, decision, preview) if decision else None
    result_json = {
        "decision": decision.model_dump(mode="json") if decision else None,
        "attempt_output_evidence": output_evidence,
        "retrieval_evaluation": retrieval_metrics,
    }
    _finish_run(
        run_id,
        trip_id,
        status=run_status,
        latency_ms=latency_ms,
        tool_call_count=0,
        result=result_json,
        validation=None,
        failure_type=failure_type,
        study_id=str(protocol["study_id"]),
    )
    record.update(
        {
            "run_status": run_status,
            "failure_type": failure_type,
            "decision_evaluation": decision_metrics,
            "retrieval_evaluation": retrieval_metrics,
            "model_call_evidence": evidence,
            "attempt_output_evidence": output_evidence,
            "metrics": {
                "task_success": bool(decision_metrics["task_success"])
                if decision_metrics
                else False,
                "retrieval_precision": retrieval_metrics["retrieval_precision"],
                "retrieval_recall": retrieval_metrics["retrieval_recall"],
                "irrelevant_memory_count": retrieval_metrics["irrelevant_memory_count"],
                "memory_conflict_count": retrieval_metrics["memory_conflict_count"],
                "context_tokens_char_over_4": retrieval_metrics["context_tokens_char_over_4"],
                "model_calls": evidence["model_calls"],
                "input_tokens": evidence["input_tokens"],
                "output_tokens": evidence["output_tokens"],
                "estimated_cost_usd": evidence["estimated_cost_usd"],
                "reserved_cost_usd": evidence["reserved_cost_usd"],
                "unknown_cost_usd": evidence["unknown_cost_usd"],
                "latency_ms": latency_ms,
            },
        }
    )
    return record


def _run_multiagent_arm(
    case: Mapping[str, Any],
    strategy_id: str,
    protocol: Mapping[str, Any],
    configured: Settings,
    *,
    max_model_calls_allowed: int,
) -> dict[str, Any]:
    request = TripRequest.model_validate(case["request"])
    run_id, trip_id = _create_run(request, protocol, str(case["id"]), strategy_id, configured)
    record: dict[str, Any] = {
        "phase": "MULTIAGENT",
        "scenario_id": case["id"],
        "strategy_id": strategy_id,
        "run_id": str(run_id),
        "trip_id": str(trip_id),
        "request": request.model_dump(mode="json"),
        "data_mode": "STATIC_REFERENCE_OR_SIMULATED_TOOLS_ONLY",
    }
    run_status, failure_type = "completed", None
    result: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    started = time.perf_counter()
    try:
        if strategy_id == "DIRECT_LLM_BASELINE":
            city_ids = list(case["candidate_city_ids"])
            city_facts = [
                {
                    "city_id": city_id,
                    "name": CITY_POINTS[city_id]["name"],
                    "fact_type": "STATIC_CITY_CATALOG",
                }
                for city_id in city_ids
                if city_id in CITY_POINTS
            ]
            proposal, evidence = propose_live_plan(
                configured,
                request,
                {
                    "information_condition": "CLOSED_WORLD_STATIC_CITY_CATALOG",
                    "complete_candidate_facts": {
                        "candidate_city_ids": city_ids,
                        "city_facts": city_facts,
                    },
                    "notice": "No live route, price, accommodation availability, or booking facts are supplied.",
                },
                str(run_id),
                call_kind="multiagent_direct_baseline",
            )
            evaluation = evaluate_direct_proposal(request, proposal, str(case["expected_outcome"]))
            result = {
                "proposal": proposal.model_dump(mode="json"),
                "evaluation": evaluation,
                "model_evidence": evidence,
            }
            record["direct_proposal"] = proposal.model_dump(mode="json")
            record["model_output_evidence"] = evidence
        else:
            output = run_multi_agent_pattern(
                strategy_id,
                request,
                max_tool_calls=3,
                max_agent_calls=18,
                max_supervisor_turns=12,
                worker_timeout_ms=5_000,
                max_model_calls=min(
                    12,
                    int(protocol["maximum_model_calls"]),
                    max_model_calls_allowed,
                ),
                live_model_settings=configured,
                live_run_id=str(run_id),
                event_sink=lambda event_type, node, message, data: _persist_multiagent_event(
                    run_id, event_type, node, message, data
                ),
            )
            itinerary = (
                TripItinerary.model_validate(output["itinerary"])
                if output.get("itinerary")
                else None
            )
            evaluation = evaluate_solver_itinerary(
                request,
                itinerary,
                str(case["expected_outcome"]),
                solver_outcome=output.get("solver_outcome") or "INSUFFICIENT_DATA",
                solver_reason=output.get("failure_reason"),
            )
            result = {"multiagent_output": output, "evaluation": evaluation}
            record["multiagent_output"] = output
        record["evaluation"] = evaluation
    except StructuredPlanOutputError as exc:
        run_status, failure_type = "failed", exc.error_type
        record["output_error_evidence"] = exc.evidence
        record["exception_evidence"] = _exception_evidence(exc)
    except Exception as exc:
        run_status, failure_type = "failed", exc.__class__.__name__
        record["exception_evidence"] = _exception_evidence(exc)
    latency_ms = int((time.perf_counter() - started) * 1000)
    evidence = _model_evidence(run_id)
    tool_call_count = (
        int(record.get("multiagent_output", {}).get("tool_call_count", 0))
        if isinstance(record.get("multiagent_output"), dict)
        else 0
    )
    _finish_run(
        run_id,
        trip_id,
        status=run_status,
        latency_ms=latency_ms,
        tool_call_count=tool_call_count,
        result=result,
        validation=evaluation,
        failure_type=failure_type,
        study_id=str(protocol["study_id"]),
    )
    record.update(
        {
            "run_status": run_status,
            "failure_type": failure_type,
            "metrics": {
                "task_success": evaluation.get("task_success") if evaluation else False,
                "hard_constraint_violations": evaluation.get("hard_constraint_violations", [])
                if evaluation
                else [],
                "model_calls": evidence["model_calls"],
                "model_calls_with_provider_identifiers": evidence[
                    "model_calls_with_provider_identifiers"
                ],
                "tool_calls_executed": tool_call_count,
                "input_tokens": evidence["input_tokens"],
                "output_tokens": evidence["output_tokens"],
                "estimated_cost_usd": evidence["estimated_cost_usd"],
                "reserved_cost_usd": evidence["reserved_cost_usd"],
                "unknown_cost_usd": evidence["unknown_cost_usd"],
                "latency_ms": latency_ms,
            },
            "model_call_evidence": evidence,
        }
    )
    return record


def _batch_snapshot(batch_id: str) -> dict[str, Any]:
    with SessionLocal() as session:
        batch = session.get(ModelBudgetBatch, batch_id)
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.batch_id == batch_id)
        ).all()
    if batch is None:
        return {
            "batch_id": batch_id,
            "exists": False,
            "attempt_count": len(attempts),
            "estimated_cost_usd": "0",
            "reserved_cost_usd": "0",
            "unknown_cost_usd": "0",
        }
    return {
        "batch_id": batch.batch_id,
        "exists": True,
        "cap_usd": str(batch.cap_usd),
        "attempt_count": len(attempts),
        "input_tokens": int(batch.input_tokens or 0),
        "output_tokens": int(batch.output_tokens or 0),
        "estimated_cost_usd": str(batch.estimated_cost_usd),
        "reserved_cost_usd": str(batch.reserved_cost_usd),
        "unknown_cost_usd": str(batch.unknown_cost_usd),
        "remaining_usd": str(
            max(
                Decimal("0"),
                Decimal(batch.cap_usd)
                - Decimal(batch.estimated_cost_usd or 0)
                - Decimal(batch.reserved_cost_usd or 0)
                - Decimal(batch.unknown_cost_usd or 0),
            )
        ),
    }


def _ledger_batch_costs(events: list[ModelUsageLedgerEvent], batch_id: str) -> Decimal:
    selected = [event for event in events if event.batch_id == batch_id]
    estimate = sum((Decimal(event.estimated_delta_usd or 0) for event in selected), Decimal("0"))
    reserved = sum((Decimal(event.reserved_delta_usd or 0) for event in selected), Decimal("0"))
    unknown = sum((Decimal(event.unknown_delta_usd or 0) for event in selected), Decimal("0"))
    return estimate + max(Decimal("0"), reserved) + unknown


def _remaining_model_calls(protocol: Mapping[str, Any], batch: Mapping[str, Any]) -> int:
    maximum = int(protocol["maximum_model_calls"])
    used = int(batch.get("attempt_count", 0))
    return max(0, maximum - used)


def _safety_stop(record: Mapping[str, Any], batch: Mapping[str, Any]) -> tuple[bool, str | None]:
    evidence = record.get("model_call_evidence") or {}
    if (
        Decimal(str(batch.get("reserved_cost_usd", "0"))) != 0
        or Decimal(str(batch.get("unknown_cost_usd", "0"))) != 0
    ):
        return True, "BATCH_HAS_RESERVED_OR_UNKNOWN_COST"
    if int(evidence.get("model_calls", 0)) <= 0:
        return True, "ARM_FAILED_BEFORE_AUDITABLE_PROVIDER_CALL"
    attempts = evidence.get("attempts", [])
    ids = {
        str(item.get("attempt_id")): item for item in evidence.get("provider_call_identifiers", [])
    }
    if len(attempts) != int(evidence.get("model_calls", 0)):
        return True, "ATTEMPT_EVIDENCE_COUNT_MISMATCH"
    for item in attempts:
        identifier = ids.get(str(item.get("attempt_id")))
        if (
            not identifier
            or not identifier.get("provider_request_id")
            or not identifier.get("provider_response_id")
        ):
            return True, "PROVIDER_REQUEST_OR_RESPONSE_IDENTIFIER_MISSING"
        if item.get("input_tokens") is None or item.get("output_tokens") is None:
            return True, "TOKEN_USAGE_MISSING"
    return False, None


def _planned_arms(registered: RegisteredGateEProtocol) -> list[dict[str, Any]]:
    protocol = registered.protocol
    dataset = registered.dataset
    arms = protocol["arms"]
    planned: list[dict[str, Any]] = []
    for case in dataset.get("memory_scenarios", []):
        for memory_strategy in arms.get("memory_strategies", []):
            planned.append(
                {
                    "phase": "MEMORY_CONTEXT",
                    "scenario_id": case["id"],
                    "strategy_id": f"MEMORY_{memory_strategy}_RELEVANT_MEMORY_RETRIEVAL",
                    "memory_strategy": memory_strategy,
                    "context_strategy": "RELEVANT_MEMORY_RETRIEVAL",
                }
            )
        for context_strategy in arms.get("context_strategies", []):
            if context_strategy == "RELEVANT_MEMORY_RETRIEVAL":
                continue
            planned.append(
                {
                    "phase": "MEMORY_CONTEXT",
                    "scenario_id": case["id"],
                    "strategy_id": f"MEMORY_HYBRID_MEMORY_{context_strategy}",
                    "memory_strategy": "HYBRID_MEMORY",
                    "context_strategy": context_strategy,
                }
            )
    for case in dataset.get("multiagent_scenarios", []):
        for strategy_id in arms.get("multiagent_patterns", []):
            planned.append(
                {"phase": "MULTIAGENT", "scenario_id": case["id"], "strategy_id": strategy_id}
            )
    return planned


def _arm_key(record: Mapping[str, Any]) -> tuple[str, str, str]:
    return str(record.get("phase")), str(record.get("scenario_id")), str(record.get("strategy_id"))


def _aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        key = (
            (str(record.get("memory_strategy")), str(record.get("context_strategy")))
            if record.get("phase") == "MEMORY_CONTEXT"
            else ("MULTIAGENT", str(record.get("strategy_id")))
        )
        grouped[key].append(record)
    summaries = []
    for (dimension, strategy), group in sorted(grouped.items()):
        metrics = (
            [row.get("decision_evaluation") or {} for row in group]
            if dimension != "MULTIAGENT"
            else [row.get("metrics") or {} for row in group]
        )
        successes = [
            bool(item.get("task_success"))
            for item in metrics
            if item.get("task_success") is not None
        ]
        summaries.append(
            {
                "dimension": dimension,
                "strategy": strategy,
                "run_count": len(group),
                "task_success_rate": round(sum(successes) / len(successes), 4)
                if successes
                else None,
                "mean_retrieval_precision": _mean(
                    (row.get("retrieval_evaluation") or {}).get("retrieval_precision")
                    for row in group
                ),
                "mean_retrieval_recall": _mean(
                    (row.get("retrieval_evaluation") or {}).get("retrieval_recall") for row in group
                ),
                "mean_model_calls": _mean(
                    (row.get("metrics") or {}).get("model_calls") for row in group
                ),
                "mean_tool_calls": _mean(
                    (row.get("metrics") or {}).get("tool_calls_executed") for row in group
                ),
                "mean_input_tokens": _mean(
                    (row.get("metrics") or {}).get("input_tokens") for row in group
                ),
                "mean_output_tokens": _mean(
                    (row.get("metrics") or {}).get("output_tokens") for row in group
                ),
                "estimated_cost_usd": str(
                    sum(
                        (
                            Decimal(str((row.get("metrics") or {}).get("estimated_cost_usd", "0")))
                            for row in group
                        ),
                        Decimal("0"),
                    )
                ),
                "mean_latency_ms": _mean(
                    (row.get("metrics") or {}).get("latency_ms") for row in group
                ),
            }
        )
    return {"summaries": summaries}


def _mean(values: Any) -> float | None:
    observed = [float(value) for value in values if value is not None]
    return round(sum(observed) / len(observed), 4) if observed else None


def _write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    fields = [
        "phase",
        "scenario_id",
        "strategy_id",
        "memory_strategy",
        "context_strategy",
        "run_status",
        "task_success",
        "model_calls",
        "tool_calls_executed",
        "input_tokens",
        "output_tokens",
        "estimated_cost_usd",
        "reserved_cost_usd",
        "unknown_cost_usd",
        "latency_ms",
        "failure_type",
        "retrieval_precision",
        "retrieval_recall",
        "context_tokens_char_over_4",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                "phase": record.get("phase"),
                "scenario_id": record.get("scenario_id"),
                "strategy_id": record.get("strategy_id"),
                "memory_strategy": record.get("memory_strategy"),
                "context_strategy": record.get("context_strategy"),
                "run_status": record.get("run_status"),
                "task_success": (
                    record.get("decision_evaluation") or record.get("metrics") or {}
                ).get("task_success"),
                "model_calls": (record.get("metrics") or {}).get("model_calls"),
                "tool_calls_executed": (record.get("metrics") or {}).get("tool_calls_executed"),
                "input_tokens": (record.get("metrics") or {}).get("input_tokens"),
                "output_tokens": (record.get("metrics") or {}).get("output_tokens"),
                "estimated_cost_usd": (record.get("metrics") or {}).get("estimated_cost_usd"),
                "reserved_cost_usd": (record.get("metrics") or {}).get("reserved_cost_usd"),
                "unknown_cost_usd": (record.get("metrics") or {}).get("unknown_cost_usd"),
                "latency_ms": (record.get("metrics") or {}).get("latency_ms"),
                "failure_type": record.get("failure_type"),
                "retrieval_precision": (record.get("retrieval_evaluation") or {}).get(
                    "retrieval_precision"
                ),
                "retrieval_recall": (record.get("retrieval_evaluation") or {}).get(
                    "retrieval_recall"
                ),
                "context_tokens_char_over_4": (record.get("retrieval_evaluation") or {}).get(
                    "context_tokens_char_over_4"
                ),
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    temp.replace(path)


def _update_cumulative_ledger(
    bundle: dict[str, Any], output_path: Path, csv_path: Path, batch: Mapping[str, Any]
) -> None:
    with SessionLocal() as session:
        campaign = session.get(ModelBudgetCampaign, (CAMPAIGN_ID, "DEEPSEEK_API"))
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.batch_id == bundle["batch_id"])
        ).all()
        events = session.scalars(
            select(ModelUsageLedgerEvent)
            .where(
                ModelUsageLedgerEvent.campaign_id == CAMPAIGN_ID,
                ModelUsageLedgerEvent.provider == "DEEPSEEK_API",
            )
            .order_by(ModelUsageLedgerEvent.event_sequence)
        ).all()
    if campaign is None or not verify_usage_ledger_chain(events):
        raise RuntimeError(
            "Post-run cumulative ledger failed campaign lookup or hash-chain verification."
        )
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    expected_estimate = Decimal(str(bundle["preflight"]["cumulative_usage"]["estimated_usd"]))
    if expected_estimate > Decimal(campaign.estimated_cost_usd or 0):
        raise RuntimeError(
            "Post-run campaign total decreased below the historical authorization record."
        )
    new_estimate = Decimal(campaign.estimated_cost_usd or 0)
    reserved = Decimal(campaign.reserved_cost_usd or 0)
    unknown = Decimal(campaign.unknown_cost_usd or 0)
    batch_cost = _ledger_batch_costs(events, str(bundle["batch_id"]))
    prior_batches = {str(row.get("batch_id")) for row in ledger.get("additional_batches", [])}
    if bundle["batch_id"] in prior_batches:
        raise RuntimeError("Post-run cumulative JSON already contains this formal Gate E batch.")
    ledger.setdefault("additional_batches", []).append(
        {
            "batch_id": bundle["batch_id"],
            "study_id": bundle["study_id"],
            "dataset_version": bundle["dataset_version"],
            "dataset_sha256": bundle["dataset_sha256"],
            "cap_usd": batch.get("cap_usd", bundle["batch_budget_cap_usd"]),
            "estimated_cost_usd": str(
                batch_cost
                - Decimal(str(batch.get("reserved_cost_usd", "0")))
                - Decimal(str(batch.get("unknown_cost_usd", "0")))
            ),
            "reserved_cost_usd": batch.get("reserved_cost_usd", "0"),
            "unknown_cost_usd": batch.get("unknown_cost_usd", "0"),
            "remaining_cap_usd": batch.get("remaining_usd", "0"),
            "attempt_count": len(attempts),
            "input_tokens": batch.get("input_tokens", 0),
            "output_tokens": batch.get("output_tokens", 0),
            "provider_request_ids_recorded": sum(
                bool(item.provider_request_id) for item in attempts
            ),
            "provider_response_ids_recorded": sum(
                bool(item.provider_response_id) for item in attempts
            ),
            "billing_reconciliation": "ESTIMATED_FROM_PROVIDER_TOKEN_USAGE; NO_TRANSACTION_LEVEL_STATEMENT",
            "result_file": output_path.name,
            "result_sha256": _sha256(output_path),
            "csv_file": csv_path.name,
            "csv_sha256": _sha256(csv_path),
            "study_status": bundle["study_status"],
            "completed_runs": sum(
                row.get("run_status") == "completed" for row in bundle["records"]
            ),
            "failed_runs": sum(row.get("run_status") == "failed" for row in bundle["records"]),
            "blocked_runs": sum(row.get("run_status") == "blocked" for row in bundle["records"]),
            "execution_status": bundle["study_status"],
        }
    )
    ledger["cumulative_estimated_deepseek_research_usage_usd"] = str(new_estimate)
    ledger["cumulative_reserved_cost_usd"] = str(reserved)
    ledger["cumulative_unknown_cost_usd"] = str(unknown)
    ledger["cumulative_input_tokens"] = int(campaign.input_tokens or 0)
    ledger["cumulative_output_tokens"] = int(campaign.output_tokens or 0)
    ledger["cumulative_model_calls"] = int(
        bundle["preflight"]["cumulative_usage"]["model_calls"]
    ) + len(attempts)
    ledger["remaining_authorized_estimate_usd"] = str(
        max(Decimal("0"), CAMPAIGN_CAP_USD - new_estimate - reserved - unknown)
    )
    _atomic_write(LEDGER_PATH, ledger)


def _execute(
    registered: RegisteredGateEProtocol,
    configured: Settings,
    preflight: dict[str, Any],
    output_path: Path,
) -> int:
    source_sha, dirty = _git_state()
    if dirty:
        raise RuntimeError(
            "Live Gate E execution requires committed, clean source and registered protocol files."
        )
    if output_path.exists() or output_path.with_suffix(".csv").exists():
        raise RuntimeError(
            "Refusing to overwrite or repeat this registered Gate E experiment output."
        )
    _claim_formal_batch(registered, preflight)
    protocol = registered.protocol
    bundle: dict[str, Any] = {
        "study_id": protocol["study_id"],
        "protocol_id": registered.protocol_id,
        "study_status": "LIVE_EXECUTION_IN_PROGRESS",
        "dataset_version": protocol["dataset_version"],
        "dataset_sha256": registered.dataset_sha256,
        "protocol_sha256": registered.protocol_sha256,
        "source_git_sha": source_sha,
        "execution_mode": "LIVE_DEEPSEEK_API_WITH_SYNTHETIC_MEMORY_AND_STATIC_OR_SIMULATED_TRAVEL_TOOLS",
        "model_provider": "DEEPSEEK_API",
        "model_identifier": protocol["model"],
        "pricing_version": protocol["pricing_version"],
        "api_credential_recorded": False,
        "api_base_recorded": False,
        "deepseek_workbench_accessed": False,
        "provider_retries": 0,
        "batch_id": protocol["batch_id"],
        "batch_budget_cap_usd": protocol["batch_cap_usd"],
        "per_run_budget_cap_usd": protocol["per_run_cap_usd"],
        "maximum_output_tokens": protocol["output_token_limit"],
        "maximum_model_calls": protocol["maximum_model_calls"],
        "planned_run_count": len(_planned_arms(registered)),
        "preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "records": [],
        "stopping_reason": None,
    }
    _atomic_write(output_path, bundle)
    fixture = json.loads(CONTEXT_FIXTURE_PATH.read_text(encoding="utf-8"))["context_fixture"]
    stop = False
    records_by_key: set[tuple[str, str, str]] = set()
    try:
        for case in registered.dataset.get("memory_scenarios", []):
            memory_strategies = protocol["arms"].get("memory_strategies", [])
            context_strategies = protocol["arms"].get("context_strategies", [])
            planned = [(memory, "RELEVANT_MEMORY_RETRIEVAL") for memory in memory_strategies]
            planned.extend(
                ("HYBRID_MEMORY", context)
                for context in context_strategies
                if context != "RELEVANT_MEMORY_RETRIEVAL"
            )
            for memory_strategy, context_strategy in planned:
                batch_before = _batch_snapshot(str(protocol["batch_id"]))
                if _remaining_model_calls(protocol, batch_before) < 1:
                    stop = True
                    bundle["stopping_reason"] = "REGISTERED_MAXIMUM_MODEL_CALLS_REACHED"
                    break
                record = _run_memory_arm(
                    case, memory_strategy, context_strategy, fixture, protocol, configured
                )
                bundle["records"].append(record)
                records_by_key.add(_arm_key(record))
                batch = _batch_snapshot(str(protocol["batch_id"]))
                bundle["database_batch_ledger_after"] = batch
                bundle["updated_at"] = datetime.now(timezone.utc).isoformat()
                _atomic_write(output_path, bundle)
                should_stop, reason = _safety_stop(record, batch)
                if should_stop:
                    stop, bundle["stopping_reason"] = True, reason
                    break
                if int(batch.get("attempt_count", 0)) >= int(protocol["maximum_model_calls"]):
                    stop, bundle["stopping_reason"] = True, "REGISTERED_MAXIMUM_MODEL_CALLS_REACHED"
                    break
            if stop:
                break
        if not stop:
            for case in registered.dataset.get("multiagent_scenarios", []):
                for strategy_id in protocol["arms"].get("multiagent_patterns", []):
                    batch_before = _batch_snapshot(str(protocol["batch_id"]))
                    remaining_calls = _remaining_model_calls(protocol, batch_before)
                    minimum_calls = 1 if strategy_id == "DIRECT_LLM_BASELINE" else 3
                    if remaining_calls < minimum_calls:
                        stop = True
                        bundle["stopping_reason"] = (
                            "REGISTERED_MAXIMUM_MODEL_CALLS_REACHED"
                            if remaining_calls == 0
                            else "INSUFFICIENT_REMAINING_MODEL_CALLS_FOR_ARM"
                        )
                        break
                    record = _run_multiagent_arm(
                        case,
                        strategy_id,
                        protocol,
                        configured,
                        max_model_calls_allowed=remaining_calls,
                    )
                    bundle["records"].append(record)
                    records_by_key.add(_arm_key(record))
                    batch = _batch_snapshot(str(protocol["batch_id"]))
                    bundle["database_batch_ledger_after"] = batch
                    bundle["updated_at"] = datetime.now(timezone.utc).isoformat()
                    _atomic_write(output_path, bundle)
                    should_stop, reason = _safety_stop(record, batch)
                    if should_stop:
                        stop, bundle["stopping_reason"] = True, reason
                        break
                    if int(batch.get("attempt_count", 0)) >= int(protocol["maximum_model_calls"]):
                        stop, bundle["stopping_reason"] = (
                            True,
                            "REGISTERED_MAXIMUM_MODEL_CALLS_REACHED",
                        )
                        break
                if stop:
                    break
    except Exception as exc:
        stop = True
        bundle["runner_error_type"] = exc.__class__.__name__
        bundle["stopping_reason"] = "RUNNER_OR_DATABASE_ERROR_NO_AUTOMATIC_RETRY"
    if stop:
        for planned in _planned_arms(registered):
            if _arm_key(planned) in records_by_key:
                continue
            bundle["records"].append(
                {
                    **planned,
                    "run_status": "blocked",
                    "blocked_reason": bundle["stopping_reason"],
                    "model_call_evidence": {"model_calls": 0},
                    "metrics": {
                        "model_calls": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "estimated_cost_usd": "0.000000",
                        "reserved_cost_usd": "0.000000",
                        "unknown_cost_usd": "0.000000",
                        "latency_ms": 0,
                    },
                }
            )
    bundle["study_status"] = "PARTIAL_STOPPED" if stop else "COMPLETED"
    bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
    bundle["database_batch_ledger_after"] = _batch_snapshot(str(protocol["batch_id"]))
    try:
        post_balance, _post_balance_equivalent = _balance_check(
            configured, batch_cap_usd=Decimal(str(protocol["batch_cap_usd"]))
        )
        bundle["execution_balance_check_after"] = {
            **post_balance,
            "balance_amount_persisted": False,
        }
    except Exception as exc:
        bundle["execution_balance_check_after"] = {
            "checked": False,
            "error_type": exc.__class__.__name__,
            "balance_amount_persisted": False,
        }
    bundle["billing_reconciliation"] = (
        "ESTIMATED_FROM_PROVIDER_TOKEN_USAGE; NO_TRANSACTION_LEVEL_STATEMENT"
    )
    bundle["analysis"] = _aggregate(bundle["records"])
    csv_path = output_path.with_suffix(".csv")
    _write_csv(csv_path, bundle["records"])
    bundle["csv_file"] = csv_path.name
    bundle["csv_sha256"] = _sha256(csv_path)
    _atomic_write(output_path, bundle)
    try:
        _update_cumulative_ledger(
            bundle, output_path, csv_path, bundle["database_batch_ledger_after"]
        )
    except Exception as exc:
        bundle["cumulative_ledger_update_error_type"] = exc.__class__.__name__
        bundle["study_status"] = "PARTIAL_STOPPED"
        bundle["stopping_reason"] = "POST_RUN_CUMULATIVE_LEDGER_RECONCILIATION_FAILED"
        _atomic_write(output_path, bundle)
        print(
            json.dumps(
                {
                    "study_status": bundle["study_status"],
                    "result_file": str(output_path),
                    "error_type": exc.__class__.__name__,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    print(
        json.dumps(
            {
                "study_status": bundle["study_status"],
                "result_file": str(output_path),
                "csv_file": str(csv_path),
                "attempt_count": bundle["database_batch_ledger_after"].get("attempt_count", 0),
                "estimated_cost_usd": bundle["database_batch_ledger_after"].get(
                    "estimated_cost_usd", "0"
                ),
                "unknown_cost_usd": bundle["database_batch_ledger_after"].get(
                    "unknown_cost_usd", "0"
                ),
                "stopping_reason": bundle["stopping_reason"],
                "balance_amount_printed": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not stop else 2


def main() -> int:
    args = _arguments()
    registered = load_registered_protocol(args.protocol)
    default_output = REPO_ROOT / str(registered.protocol["execution_output"])
    output_path = (args.output or default_output).resolve()
    try:
        output_path.relative_to((REPO_ROOT / "research" / "results").resolve())
    except ValueError as exc:
        raise SystemExit("Gate E evidence must be written under research/results.") from exc
    if args.output is not None and output_path != default_output:
        raise SystemExit("A registered protocol cannot change its frozen output path.")
    if args.execute:
        source_sha, dirty = _git_state()
        if dirty:
            raise SystemExit(
                "Live Gate E execution requires committed, clean source and registered protocol files."
            )
    configured = _settings_for_protocol(registered.protocol)
    preflight = _prepare(registered, configured, output_path=output_path)
    if args.prepare:
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        return 0
    return _execute(registered, configured, preflight, output_path)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (GateEProtocolError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
