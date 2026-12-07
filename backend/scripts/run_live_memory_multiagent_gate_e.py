from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Literal, Mapping
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.agent.multi_agent import (
    MULTI_AGENT_PATTERNS,
    SUPERVISOR_PLAN_OUTPUT_EXAMPLE,
    SUPERVISOR_PLAN_OUTPUT_FIELD,
    run_multi_agent_pattern,
)
from app.agent.provider import (
    StructuredPlanOutputError,
    invoke_live_structured,
    propose_live_plan,
)
from app.config.settings import Settings, live_provider_configuration_blockers, settings
from app.domain.schemas import TripItinerary, TripRequest
from app.evaluation.planning_strategies import evaluate_direct_proposal, evaluate_solver_itinerary
from app.memory.context import (
    CONTEXT_STRATEGIES,
    EMBEDDING_MIN_SIMILARITY,
    MEMORY_STRATEGIES,
    build_context_preview,
)
from app.memory.embeddings import (
    MODEL_DIMENSIONS,
    MODEL_ID,
    MODEL_REVISION,
    embed_texts,
)
from app.memory.schemas import ContextPreviewRequest
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelBudgetBatch,
    ModelCallAttempt,
    Trip,
    TripRevision,
)
from app.tools.simulated_environment import CITY_POINTS
from scripts.run_live_planning_comparison import (
    _balance_check,
    _finish_run,
    _model_catalog_check,
    _model_evidence,
)

STUDY_ID = "voyagemind-v2.0-memory-multiagent-live-v5-supervisor-output-key"
MODEL_NAME = "deepseek-flash"
PRICING_VERSION = "deepseek-official-pricing-2026-12-07-peak"
BATCH_ID = "voyagemind-v2.0-deepseek-gate-e-memory-multiagent-v5"
BATCH_CAP_USD = Decimal("0.109909")
GATE_E_PHASE_CAP_USD = Decimal("0.120000")
GATE_E_BATCH_PREFIX = "voyagemind-v2.0-deepseek-gate-e-memory-multiagent"
PER_RUN_CAP_USD = Decimal("0.015000")
MAX_OUTPUT_TOKENS = 500
MAX_MEMORY_SUMMARY_CHARS = 300
MAX_MODEL_CALLS = 60
MAX_CUMULATIVE_USD = Decimal("1.000000")
EXPECTED_PROTOCOL_SHA256 = "35653d7e30de30e5a0aee2f887ec5ed75773ddc6f9db8d08b1e2c39d2ec92e5a"
EXPECTED_CONTEXT_FIXTURE_SHA256 = "36c8057957d7cc8094278ebfbfc8c4df93faf99d5b223014531542bcfe567a66"
EXPECTED_MODEL_ONNX_SHA256 = "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5"
REPO_ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = REPO_ROOT / "backend" / "app" / "evaluation" / "datasets" / "memory-multiagent-live-v5-supervisor-output-key.json"
CONTEXT_FIXTURE_PATH = REPO_ROOT / "backend" / "app" / "memory" / "datasets" / "memory-context-v1.json"
LEDGER_PATH = REPO_ROOT / "research" / "results" / "v1.1.0" / "DEEPSEEK_MODEL_USAGE_LEDGER.json"
DEFAULT_OUTPUT_PATH = REPO_ROOT / "research" / "results" / "v1.1.0" / "MEMORY_MULTIAGENT_DEEPSEEK_V5_SUPERVISOR_OUTPUT_KEY.json"


class MemoryAgentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    budget_total_minor: int | None = Field(default=None, ge=1, le=100_000_000)
    transportation: Literal[
        "driving", "public_transit", "flight", "mixed", "unspecified", "ask_user"
    ]
    selected_activities: list[str] = Field(default_factory=list, max_length=8)
    clarification_required: bool
    summary: str = Field(min_length=1, max_length=500)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the registered, budget-capped Gate E live pilot.")
    parser.add_argument("--mode", choices=("preflight", "live"), required=True)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    return parser.parse_args()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalized_text_sha256(path: Path) -> str:
    """Hash text assets consistently across LF and Windows CRLF checkouts."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _git_state() -> tuple[str, bool]:
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()
    )
    return sha, dirty


def _load_protocol() -> tuple[dict[str, Any], str, dict[str, Any]]:
    raw = PROTOCOL_PATH.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_PROTOCOL_SHA256:
        raise RuntimeError("The registered Gate E protocol differs from the committed runner protocol.")
    protocol = json.loads(raw)
    if protocol.get("study_id") != STUDY_ID or protocol.get("status") != "REGISTERED_NOT_EXECUTED":
        raise RuntimeError("Gate E must be the registered, not-yet-executed protocol.")
    model_protocol = protocol.get("model_protocol", {})
    if (
        model_protocol.get("batch_id") != BATCH_ID
        or Decimal(str(model_protocol.get("batch_cap_usd"))) != BATCH_CAP_USD
        or Decimal(str(model_protocol.get("per_run_cap_usd"))) != PER_RUN_CAP_USD
        or int(model_protocol.get("output_token_limit", 0)) != MAX_OUTPUT_TOKENS
        or int(protocol.get("maximum_model_calls", 0)) != MAX_MODEL_CALLS
        or Decimal(str(model_protocol.get("maximum_cumulative_authorized_estimate_usd")))
        != MAX_CUMULATIVE_USD
        or Decimal(str(model_protocol.get("gate_e_phase_cap_usd"))) != GATE_E_PHASE_CAP_USD
        or int(protocol.get("memory_prompt_constraints", {}).get("summary_max_chars", 0))
        != MAX_MEMORY_SUMMARY_CHARS
        or Decimal(str(model_protocol.get("embedding_similarity_floor")))
        != Decimal(str(EMBEDDING_MIN_SIMILARITY))
    ):
        raise RuntimeError("Gate E runner limits differ from the committed preregistration.")
    context_hash = _normalized_text_sha256(CONTEXT_FIXTURE_PATH)
    if context_hash != EXPECTED_CONTEXT_FIXTURE_SHA256:
        raise RuntimeError("The historical memory context fixture changed after registration.")
    if protocol.get("context_fixture_source", {}).get("sha256") != context_hash:
        raise RuntimeError("Gate E references a different historical context fixture.")
    if set(protocol.get("memory_strategies", [])) != set(MEMORY_STRATEGIES):
        raise RuntimeError("The registered Gate E memory strategy set changed.")
    if set(protocol.get("context_strategies", [])) != set(CONTEXT_STRATEGIES):
        raise RuntimeError("The registered Gate E context strategy set changed.")
    if tuple(protocol.get("multiagent_patterns", [])[1:]) != MULTI_AGENT_PATTERNS:
        raise RuntimeError("The registered Gate E multi-agent pattern set changed.")
    memory_case_ids = [case.get("id") for case in protocol.get("memory_cases", [])]
    multiagent_case_ids = [case.get("id") for case in protocol.get("multiagent_cases", [])]
    if memory_case_ids:
        raise RuntimeError("Gate E V5 must not repeat any previously exposed memory case.")
    if multiagent_case_ids != ["multiagent-queenstown-te-anau-02"]:
        raise RuntimeError("Gate E V5 must contain only the unexposed multi-agent case.")
    exclusions = protocol.get("exposure_exclusions", {})
    if exclusions.get("prior_exposed_memory_case_ids") != [
        "semantic-green-spaces-01",
        "current-request-transport-override-02",
        "confirmed-transport-conflict-03",
    ]:
        raise RuntimeError("Gate E V5 must explicitly exclude all memory cases exposed in V2 through V4.")
    if exclusions.get("prior_exposed_multiagent_case_ids") != ["multiagent-auckland-rotorua-01"]:
        raise RuntimeError("Gate E V5 must explicitly exclude the multi-agent case exposed in V4.")
    if exclusions.get("prior_multiagent_model_calls") != 5:
        raise RuntimeError("Gate E V5 exposure metadata does not match the V4 multi-agent call count.")
    prompt_constraints = protocol.get("multiagent_prompt_constraints", {})
    if (
        prompt_constraints.get("supervisor_plan_output_key") != SUPERVISOR_PLAN_OUTPUT_FIELD
        or prompt_constraints.get("supervisor_plan_output_example") != SUPERVISOR_PLAN_OUTPUT_EXAMPLE
    ):
        raise RuntimeError("Gate E V5 supervisor prompt constraints differ from the runner implementation.")
    return protocol, digest, json.loads(CONTEXT_FIXTURE_PATH.read_text(encoding="utf-8"))["context_fixture"]


def _settings_for_gate() -> Settings:
    if not settings.deepseek_api_key:
        raise RuntimeError("DeepSeek API credential is not configured; its value is never displayed.")
    if settings.api_base not in {None, "https://api.deepseek.com"}:
        raise RuntimeError("The configured endpoint is not the official DeepSeek API base URL.")
    model_path = settings.embedding_model_path or (REPO_ROOT / "work" / "voyagemind-minilm-snapshot")
    configured = settings.model_copy(
        update={
            "model_mode": "LIVE_MODEL",
            "model_provider": "DEEPSEEK_API",
            "model_name": MODEL_NAME,
            "api_base": "https://api.deepseek.com",
            "model_input_usd_per_million_tokens": Decimal("0.30"),
            "model_output_usd_per_million_tokens": Decimal("1.20"),
            "model_pricing_version": PRICING_VERSION,
            "max_cost_usd": PER_RUN_CAP_USD,
            "max_batch_cost_usd": BATCH_CAP_USD,
            "budget_batch_id": BATCH_ID,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "timeout_seconds": 30,
            "max_tool_calls": 3,
            "max_steps": 3,
            "embedding_model_path": model_path,
        }
    )
    if configured.model_provider != "DEEPSEEK_API" or configured.model_mode != "LIVE_MODEL":
        raise RuntimeError("Gate E requires its process-local DeepSeek LIVE_MODEL configuration.")
    if configured.model_name != MODEL_NAME or configured.api_base not in {None, "https://api.deepseek.com"}:
        raise RuntimeError("Gate E permits only the registered DeepSeek model and official endpoint.")
    if configured.model_pricing_version != PRICING_VERSION:
        raise RuntimeError("Gate E requires the registered official peak price card.")
    if configured.model_input_usd_per_million_tokens != Decimal("0.30"):
        raise RuntimeError("Gate E input price differs from the registered rate card.")
    if configured.model_output_usd_per_million_tokens != Decimal("1.20"):
        raise RuntimeError("Gate E output price differs from the registered rate card.")
    blockers = live_provider_configuration_blockers(configured)
    if blockers:
        raise RuntimeError("DeepSeek live configuration is incomplete: " + " ".join(blockers))
    if configured.embedding_model_path is None:
        raise RuntimeError("The fixed local embedding model path is not configured.")
    model_file = configured.embedding_model_path / "model.onnx"
    if not model_file.is_file() or _sha256(model_file) != EXPECTED_MODEL_ONNX_SHA256:
        raise RuntimeError("The pinned local ONNX model is absent or has an unexpected checksum.")
    vectors = embed_texts(
        ["a leafy outdoor place", "botanical gardens and arboretums"],
        model_path=configured.embedding_model_path,
    )
    if len(vectors) != 2 or any(len(vector) != MODEL_DIMENSIONS for vector in vectors):
        raise RuntimeError("The pinned local embedding model failed its CPU-only smoke check.")
    return configured


def _database_deepseek_usage() -> dict[str, Any]:
    with SessionLocal() as session:
        attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.provider == "DEEPSEEK_API")
        ).all()
        batches = session.scalars(select(ModelBudgetBatch)).all()
    estimated = sum((Decimal(item.estimated_cost_usd or 0) for item in attempts), Decimal("0"))
    reserved = sum(
        (Decimal(item.reserved_cost_usd or 0) for item in attempts if item.status == "RESERVED"), Decimal("0")
    )
    unknown = sum(
        (Decimal(item.reserved_cost_usd or 0) for item in attempts if item.status == "UNKNOWN"), Decimal("0")
    )
    return {
        "estimated_cost_usd": estimated,
        "reserved_cost_usd": reserved,
        "unknown_cost_usd": unknown,
        "input_tokens": sum(int(item.input_tokens or 0) for item in attempts),
        "output_tokens": sum(int(item.output_tokens or 0) for item in attempts),
        "attempt_count": len(attempts),
        "pending_or_unknown_attempts": sum(item.status in {"RESERVED", "UNKNOWN"} for item in attempts),
        "budget_batches": batches,
    }


def _batch_snapshot() -> dict[str, Any]:
    with SessionLocal() as session:
        batch = session.get(ModelBudgetBatch, BATCH_ID)
        attempts = session.scalars(select(ModelCallAttempt).where(ModelCallAttempt.batch_id == BATCH_ID)).all()
    if batch is None:
        return {
            "batch_id": BATCH_ID,
            "exists": False,
            "cap_usd": str(BATCH_CAP_USD),
            "estimated_cost_usd": "0.000000",
            "reserved_cost_usd": "0.000000",
            "unknown_cost_usd": "0.000000",
            "input_tokens": 0,
            "output_tokens": 0,
            "attempt_count": len(attempts),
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
        "within_registered_cap": (
            Decimal(batch.estimated_cost_usd or 0)
            + Decimal(batch.reserved_cost_usd or 0)
            + Decimal(batch.unknown_cost_usd or 0)
            <= BATCH_CAP_USD
        ),
    }


def _held_cost(item: Mapping[str, Any] | ModelBudgetBatch) -> Decimal:
    def value(key: str) -> Decimal:
        raw = item.get(key, 0) if isinstance(item, Mapping) else getattr(item, key, 0)
        return Decimal(raw or 0)

    return value("estimated_cost_usd") + value("reserved_cost_usd") + value("unknown_cost_usd")


def _gate_e_phase_remaining(
    ledger_batches: list[Mapping[str, Any]], database_batches: list[Mapping[str, Any] | ModelBudgetBatch]
) -> Decimal:
    ledger_usage = sum((_held_cost(item) for item in ledger_batches), Decimal("0"))
    database_usage = sum((_held_cost(item) for item in database_batches), Decimal("0"))
    if ledger_usage != database_usage:
        raise RuntimeError("Gate E phase usage differs between the cumulative ledger and PostgreSQL.")
    return GATE_E_PHASE_CAP_USD - database_usage


def _preflight(configured: Settings) -> dict[str, Any]:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    ledger_estimate = Decimal(str(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "0")))
    ledger_reserved = Decimal(str(ledger.get("cumulative_reserved_cost_usd", "0")))
    ledger_unknown = Decimal(str(ledger.get("cumulative_unknown_cost_usd", "0")))
    db = _database_deepseek_usage()
    if ledger_reserved or ledger_unknown or db["reserved_cost_usd"] or db["unknown_cost_usd"]:
        raise RuntimeError("Existing DeepSeek research has reserved or unknown cost; Gate E is blocked.")
    cumulative_baseline = max(ledger_estimate, db["estimated_cost_usd"])
    if cumulative_baseline + BATCH_CAP_USD > MAX_CUMULATIVE_USD:
        raise RuntimeError("Gate E batch cap would exceed the existing-balance USD 1 authorization.")
    prior = next((item for item in ledger.get("additional_batches", []) if item.get("batch_id") == BATCH_ID), None)
    if prior is not None:
        raise RuntimeError("Gate E batch already appears in the historical usage ledger; refusing another run.")
    ledger_gate_e_batches = [
        item
        for item in ledger.get("additional_batches", [])
        if str(item.get("batch_id", "")).startswith(GATE_E_BATCH_PREFIX)
    ]
    db_gate_e_batches = [
        item for item in db["budget_batches"] if item.batch_id.startswith(GATE_E_BATCH_PREFIX)
    ]
    gate_e_phase_remaining = _gate_e_phase_remaining(ledger_gate_e_batches, db_gate_e_batches)
    if gate_e_phase_remaining < 0 or BATCH_CAP_USD > gate_e_phase_remaining:
        raise RuntimeError("Gate E V3 cap would exceed the original Gate E phase budget.")
    db_gate_e_usage = GATE_E_PHASE_CAP_USD - gate_e_phase_remaining
    existing = _batch_snapshot()
    if Decimal(existing["cap_usd"]) > BATCH_CAP_USD:
        raise RuntimeError("Existing Gate E PostgreSQL batch cap exceeds the preregistered limit.")
    if Decimal(existing["reserved_cost_usd"]) or Decimal(existing["unknown_cost_usd"]):
        raise RuntimeError("Existing Gate E PostgreSQL batch has reserved or unknown cost.")
    if Decimal(existing["estimated_cost_usd"]) > BATCH_CAP_USD:
        raise RuntimeError("Existing Gate E PostgreSQL batch exceeds its preregistered limit.")
    model_catalog = _model_catalog_check(configured)
    balance, _balance_equivalent = _balance_check(configured, batch_cap_usd=BATCH_CAP_USD)
    return {
        "provider": "DEEPSEEK_API",
        "official_endpoint": "https://api.deepseek.com",
        "model": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "api_credential_configured": True,
        "api_credential_value_recorded": False,
        "account_console_accessed": False,
        "deepseek_workbench_accessed": False,
        "top_up_or_payment_setting_changed": False,
        "official_read_only_model_catalog_check": model_catalog,
        "official_read_only_balance_check": balance,
        "local_embedding_model": {
            "id": MODEL_ID,
            "revision": MODEL_REVISION,
            "dimensions": MODEL_DIMENSIONS,
            "onnx_sha256_verified": True,
            "local_files_only": True,
            "network_download_during_experiment": False,
        },
        "cumulative_baseline_estimate_usd": str(cumulative_baseline),
        "batch_cap_usd": str(BATCH_CAP_USD),
        "cumulative_maximum_if_gate_e_uses_full_cap_usd": str(cumulative_baseline + BATCH_CAP_USD),
        "authorized_cumulative_limit_usd": str(MAX_CUMULATIVE_USD),
        "gate_e_phase_cap_usd": str(GATE_E_PHASE_CAP_USD),
        "gate_e_prior_held_usage_usd": str(db_gate_e_usage),
        "gate_e_phase_remaining_before_v3_usd": str(gate_e_phase_remaining),
        "database_deepseek_attempts_before_gate_e": db["attempt_count"],
        "database_deepseek_pending_or_unknown_attempts": db["pending_or_unknown_attempts"],
        "existing_gate_e_batch": existing,
    }


def _atomic_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    temp.replace(path)


def _fixture_request(case: Mapping[str, Any], fixture: Mapping[str, Any]) -> ContextPreviewRequest:
    return ContextPreviewRequest(
        goal=case["goal"],
        current_request=case["current_request"],
        requested_preference_keys=case.get("requested_preference_keys", []),
        messages=fixture["messages"],
        tool_results=fixture["tool_results"],
        current_plan=fixture["current_plan"],
        permissions=fixture["permissions"],
        tool_sources=fixture["tool_sources"],
        task_state=fixture["task_state"],
        memory_strategy="NO_MEMORY",
        context_strategy="RELEVANT_MEMORY_RETRIEVAL",
        token_budget=100_000,
        as_of=datetime(2026, 12, 7, tzinfo=timezone.utc),
    )


def _create_gate_e_run(
    request: TripRequest,
    case_id: str,
    strategy_id: str,
    configured: Settings,
) -> tuple[UUID, UUID]:
    """Persist the live provider selected by this runner's process-local Settings copy."""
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
                reason=f"{STUDY_ID}:{case_id}:{strategy_id}",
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
            **_gate_e_run_fields(configured),
        )
        session.add(run)
        session.flush()
        session.add(
            AgentEvent(
                run_id=run.id,
                event_type="run.started",
                node=STUDY_ID,
                message="Registered Gate E strategy run started.",
                data_json={
                    "study_id": STUDY_ID,
                    "scenario_id": case_id,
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


def _gate_e_run_fields(configured: Settings) -> dict[str, Any]:
    """Keep persisted AgentRun provider metadata aligned with the live call Settings."""
    return {
        "model_provider": configured.model_provider,
        "model_name": configured.model_name,
        "model_budget_cap_usd": PER_RUN_CAP_USD,
        "budget_batch_id": BATCH_ID,
    }


def _db_trip_request(goal: str, current_request: Mapping[str, Any]) -> TripRequest:
    return TripRequest(
        goal=goal,
        destination=current_request.get("destination"),
        currency=str(current_request.get("currency", "NZD")),
        budget_total_minor=current_request.get("budget_total_minor"),
        transportation=current_request.get("transportation") or "driving",
    )


def _memory_retrieval_metrics(preview: Mapping[str, Any], case: Mapping[str, Any]) -> dict[str, Any]:
    returned_ids = {
        str(item["id"])
        for item in preview["context"]["memories"]
        if isinstance(item, Mapping) and item.get("id") is not None
    }
    expected_ids = set(case.get("expected_relevant_memory_ids", []))
    true_positives = len(returned_ids & expected_ids)
    precision = true_positives / len(returned_ids) if returned_ids else (1.0 if not expected_ids else 0.0)
    recall = true_positives / len(expected_ids) if expected_ids else (1.0 if not returned_ids else 0.0)
    return {
        "expected_relevant_memory_ids": sorted(expected_ids),
        "retrieved_memory_ids": sorted(returned_ids),
        "retrieval_precision": round(precision, 4),
        "retrieval_recall": round(recall, 4),
        "irrelevant_memory_count": len(returned_ids - expected_ids),
        "memory_conflict_count": len(preview["memory_conflicts"]),
        "context_tokens_char_over_4": preview["estimated_tokens_char_over_4"],
        "preservation": preview["preservation"],
        "embedding_method": preview["embedding_method"],
        "embedding_model": preview["embedding_model"],
        "embedding_scores": preview["embedding_scores"],
    }


def _memory_decision_metrics(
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
        hard_constraint_match = hard_constraint_match and decision.transportation == current["transportation"]
    activity_terms = [term.casefold() for term in case.get("expected_activity_terms", [])]
    selected_text = " ".join(decision.selected_activities).casefold()
    activity_match: bool | None = None
    if activity_terms and case.get("preference_application_expected_when_retrieved"):
        retrieved = set(_memory_retrieval_metrics(preview, case)["retrieved_memory_ids"])
        if retrieved.intersection(case.get("expected_relevant_memory_ids", [])):
            activity_match = any(term in selected_text for term in activity_terms)
    expected_transport = case.get("expected_transportation")
    transport_match = decision.transportation == expected_transport if expected_transport else None
    clarification_expected = case.get("expected_clarification_when_memories_retrieved")
    clarification_match: bool | None = None
    if case.get("expected_clarification_required"):
        clarification_match = decision.clarification_required and decision.transportation in {
            "ask_user",
            "unspecified",
        }
    elif clarification_expected:
        expected_ids = set(case.get("expected_relevant_memory_ids", []))
        retrieved_ids = set(_memory_retrieval_metrics(preview, case)["retrieved_memory_ids"])
        if expected_ids.issubset(retrieved_ids):
            clarification_match = decision.clarification_required and decision.transportation in {
                "ask_user",
                "unspecified",
            }
    success_checks = [hard_constraint_match]
    if activity_match is not None:
        success_checks.append(activity_match)
    if transport_match is not None:
        success_checks.append(transport_match)
    if clarification_match is not None:
        success_checks.append(clarification_match)
    return {
        "task_success": all(success_checks),
        "hard_constraint_match": hard_constraint_match,
        "saved_activity_preference_satisfied": activity_match,
        "explicit_transport_override_satisfied": transport_match,
        "conflict_clarification_satisfied": clarification_match,
        "decision": decision.model_dump(mode="json"),
    }


def _run_memory_arm(
    protocol: Mapping[str, Any],
    case: Mapping[str, Any],
    memory_strategy: str,
    context_strategy: str,
    fixture: Mapping[str, Any],
    configured: Settings,
) -> tuple[dict[str, Any], bool]:
    request = _fixture_request(case, fixture).model_copy(
        update={"memory_strategy": memory_strategy, "context_strategy": context_strategy}
    )
    preview = build_context_preview(
        request,
        list(case["memories"]),
        embedder=lambda texts: embed_texts(texts, model_path=configured.embedding_model_path),
    )
    trip_request = _db_trip_request(case["goal"], case["current_request"])
    strategy_id = f"MEMORY_{memory_strategy}_{context_strategy}"
    run_id, trip_id = _create_gate_e_run(trip_request, str(case["id"]), strategy_id, configured)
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
    run_status = "completed"
    failure_type: str | None = None
    decision: MemoryAgentDecision | None = None
    output_evidence: dict[str, Any] | None = None
    started = time.perf_counter()
    try:
        decision, output_evidence = invoke_live_structured(
            configured,
            MemoryAgentDecision,
            (
                "You are the VoyageMind memory-aware planning agent. Follow the current request and hard constraints. "
                "Apply only a retrieved, user-confirmed semantic preference when it does not conflict with the current "
                "request or another memory. Conflicts require clarification. Inferred or unconfirmed memories are "
                "informational only. Do not claim current prices, live availability, bookings, or purchases. Return "
                f"one concise JSON decision matching the required schema; summary must be no more than "
                f"{MAX_MEMORY_SUMMARY_CHARS} characters; do not emit hidden reasoning."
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
        run_status = "failed"
        failure_type = exc.error_type
        output_evidence = exc.evidence
    except Exception as exc:
        run_status = "failed"
        failure_type = exc.__class__.__name__
    latency_ms = int((time.perf_counter() - started) * 1000)
    model_evidence = _model_evidence(run_id)
    result_json = {
        "decision": decision.model_dump(mode="json") if decision else None,
        "provider_output": output_evidence.get("raw_output") if output_evidence else None,
        "attempt_evidence": output_evidence,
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
        study_id=STUDY_ID,
    )
    record["run_status"] = run_status
    record["failure_type"] = failure_type
    record["decision_evaluation"] = (
        _memory_decision_metrics(case, decision, preview) if decision is not None else None
    )
    record["retrieval_evaluation"] = _memory_retrieval_metrics(preview, case)
    record["model_call_evidence"] = model_evidence
    record["metrics"] = {
        "model_calls": model_evidence["model_calls"],
        "model_calls_with_provider_identifiers": model_evidence["model_calls_with_provider_identifiers"],
        "input_tokens": model_evidence["input_tokens"],
        "output_tokens": model_evidence["output_tokens"],
        "estimated_cost_usd": model_evidence["estimated_cost_usd"],
        "reserved_cost_usd": model_evidence["reserved_cost_usd"],
        "unknown_cost_usd": model_evidence["unknown_cost_usd"],
        "latency_ms": latency_ms,
    }
    record["attempt_output_evidence"] = output_evidence
    return record, _should_stop(run_status, model_evidence)


def _multiagent_run(
    case: Mapping[str, Any],
    strategy_id: str,
    configured: Settings,
) -> tuple[dict[str, Any], bool]:
    request = TripRequest.model_validate(case["request"])
    run_id, trip_id = _create_gate_e_run(request, str(case["id"]), strategy_id, configured)
    record: dict[str, Any] = {
        "phase": "MULTIAGENT",
        "scenario_id": case["id"],
        "strategy_id": strategy_id,
        "run_id": str(run_id),
        "trip_id": str(trip_id),
        "request": request.model_dump(mode="json"),
        "data_mode": "STATIC_REFERENCE_OR_SIMULATED_TOOLS_ONLY",
    }
    run_status = "completed"
    failure_type: str | None = None
    result: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    started = time.perf_counter()
    try:
        if strategy_id == "DIRECT_LLM_BASELINE":
            city_ids = list(case["candidate_city_ids"])
            city_facts = [
                {"city_id": city_id, "name": CITY_POINTS[city_id]["name"], "fact_type": "STATIC_CITY_CATALOG"}
                for city_id in city_ids
                if city_id in CITY_POINTS
            ]
            proposal, evidence = propose_live_plan(
                configured,
                request,
                {
                    "information_condition": "CLOSED_WORLD_STATIC_CITY_CATALOG",
                    "complete_candidate_facts": {"candidate_city_ids": city_ids, "city_facts": city_facts},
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
                max_model_calls=12,
                live_model_settings=configured,
                live_run_id=str(run_id),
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
        run_status = "failed"
        failure_type = exc.error_type
        record["output_error_evidence"] = exc.evidence
    except Exception as exc:
        run_status = "failed"
        failure_type = exc.__class__.__name__
    latency_ms = int((time.perf_counter() - started) * 1000)
    model_evidence = _model_evidence(run_id)
    tool_call_count = 0
    if strategy_id != "DIRECT_LLM_BASELINE" and isinstance(record.get("multiagent_output"), dict):
        tool_call_count = int(record["multiagent_output"].get("tool_call_count", 0))
    _finish_run(
        run_id,
        trip_id,
        status=run_status,
        latency_ms=latency_ms,
        tool_call_count=tool_call_count,
        result=result,
        validation=evaluation,
        failure_type=failure_type,
        study_id=STUDY_ID,
    )
    record["run_status"] = run_status
    record["failure_type"] = failure_type
    record["metrics"] = {
        "task_success": evaluation.get("task_success") if evaluation else False,
        "hard_constraint_violations": evaluation.get("hard_constraint_violations", []) if evaluation else [],
        "model_calls": model_evidence["model_calls"],
        "model_calls_with_provider_identifiers": model_evidence["model_calls_with_provider_identifiers"],
        "tool_calls_executed": tool_call_count,
        "input_tokens": model_evidence["input_tokens"],
        "output_tokens": model_evidence["output_tokens"],
        "estimated_cost_usd": model_evidence["estimated_cost_usd"],
        "reserved_cost_usd": model_evidence["reserved_cost_usd"],
        "unknown_cost_usd": model_evidence["unknown_cost_usd"],
        "latency_ms": latency_ms,
    }
    record["model_call_evidence"] = model_evidence
    return record, _should_stop(run_status, model_evidence)


def _should_stop(run_status: str, evidence: Mapping[str, Any]) -> bool:
    ids = evidence.get("provider_call_identifiers", [])
    identifiers_complete = len(ids) == int(evidence.get("model_calls", 0)) and all(
        item.get("provider_request_id") and item.get("provider_response_id")
        for item in ids
    )
    return bool(
        run_status != "completed"
        or evidence.get("unknown_or_pending_cost")
        or evidence.get("reserved_cost_usd") != "0"
        or evidence.get("unknown_cost_usd") != "0"
        or int(evidence.get("model_calls", 0)) == 0
        or not identifiers_complete
        or any(item.get("input_tokens") is None or item.get("output_tokens") is None for item in evidence.get("attempts", []))
    )


def _iter_memory_case(
    protocol: Mapping[str, Any],
    case: Mapping[str, Any],
    fixture: Mapping[str, Any],
    configured: Settings,
) -> Iterator[tuple[dict[str, Any], bool]]:
    for memory_strategy in protocol["memory_strategies"]:
        row = _run_memory_arm(
            protocol,
            case,
            memory_strategy,
            "RELEVANT_MEMORY_RETRIEVAL",
            fixture,
            configured,
        )
        yield row
        if row[1]:
            return
    for context_strategy in protocol["context_strategies"]:
        if context_strategy == "RELEVANT_MEMORY_RETRIEVAL":
            continue
        row = _run_memory_arm(
            protocol,
            case,
            "HYBRID_MEMORY",
            context_strategy,
            fixture,
            configured,
        )
        yield row
        if row[1]:
            return


def _planned_arms(protocol: Mapping[str, Any]) -> list[dict[str, Any]]:
    planned: list[dict[str, Any]] = []
    for case in protocol["memory_cases"]:
        for memory_strategy in protocol["memory_strategies"]:
            context_strategy = "RELEVANT_MEMORY_RETRIEVAL"
            planned.append(
                {
                    "phase": "MEMORY_CONTEXT",
                    "scenario_id": case["id"],
                    "strategy_id": f"MEMORY_{memory_strategy}_{context_strategy}",
                    "memory_strategy": memory_strategy,
                    "context_strategy": context_strategy,
                }
            )
        for context_strategy in protocol["context_strategies"]:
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
    for case in protocol["multiagent_cases"]:
        for strategy_id in protocol["multiagent_patterns"]:
            planned.append(
                {"phase": "MULTIAGENT", "scenario_id": case["id"], "strategy_id": strategy_id}
            )
    return planned


def _arm_key(record: Mapping[str, Any]) -> tuple[str, str, str]:
    return (str(record.get("phase")), str(record.get("scenario_id")), str(record.get("strategy_id")))


def _aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if record.get("phase") == "MEMORY_CONTEXT":
            key = (str(record.get("memory_strategy")), str(record.get("context_strategy")))
        else:
            key = ("MULTIAGENT", str(record.get("strategy_id")))
        grouped[key].append(record)
    summaries: list[dict[str, Any]] = []
    for (dimension, strategy), group in sorted(grouped.items()):
        metrics = [row.get("decision_evaluation") or {} for row in group]
        if dimension == "MULTIAGENT":
            metrics = [row.get("metrics") or {} for row in group]
        tasks = [bool(item.get("task_success")) for item in metrics if item.get("task_success") is not None]
        summaries.append(
            {
                "dimension": dimension,
                "strategy": strategy,
                "run_count": len(group),
                "task_success_rate": round(sum(tasks) / len(tasks), 4) if tasks else None,
                "mean_retrieval_precision": _mean(
                    (row.get("retrieval_evaluation") or {}).get("retrieval_precision") for row in group
                ),
                "mean_retrieval_recall": _mean(
                    (row.get("retrieval_evaluation") or {}).get("retrieval_recall") for row in group
                ),
                "hard_constraint_match_rate": _mean(
                    1.0 if item.get("hard_constraint_match") else 0.0
                    for item in metrics
                    if item.get("hard_constraint_match") is not None
                ),
                "mean_model_calls": _mean((row.get("metrics") or {}).get("model_calls") for row in group),
                "mean_tool_calls": _mean((row.get("metrics") or {}).get("tool_calls_executed") for row in group),
                "mean_input_tokens": _mean((row.get("metrics") or {}).get("input_tokens") for row in group),
                "mean_output_tokens": _mean((row.get("metrics") or {}).get("output_tokens") for row in group),
                "estimated_cost_usd": str(
                    sum(
                        (Decimal((row.get("metrics") or {}).get("estimated_cost_usd", "0")) for row in group),
                        Decimal("0"),
                    )
                ),
                "mean_latency_ms": _mean((row.get("metrics") or {}).get("latency_ms") for row in group),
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
        "retrieval_precision",
        "retrieval_recall",
        "hard_constraint_match",
        "saved_activity_preference_satisfied",
        "explicit_transport_override_satisfied",
        "conflict_clarification_satisfied",
        "model_calls",
        "tool_calls_executed",
        "input_tokens",
        "output_tokens",
        "estimated_cost_usd",
        "reserved_cost_usd",
        "unknown_cost_usd",
        "latency_ms",
        "failure_type",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for record in records:
        retrieval = record.get("retrieval_evaluation") or {}
        decision = record.get("decision_evaluation") or {}
        metrics = record.get("metrics") or {}
        writer.writerow(
            {
                "phase": record.get("phase"),
                "scenario_id": record.get("scenario_id"),
                "strategy_id": record.get("strategy_id"),
                "memory_strategy": record.get("memory_strategy"),
                "context_strategy": record.get("context_strategy"),
                "run_status": record.get("run_status"),
                "task_success": decision.get("task_success", metrics.get("task_success")),
                "retrieval_precision": retrieval.get("retrieval_precision"),
                "retrieval_recall": retrieval.get("retrieval_recall"),
                "hard_constraint_match": decision.get("hard_constraint_match"),
                "saved_activity_preference_satisfied": decision.get("saved_activity_preference_satisfied"),
                "explicit_transport_override_satisfied": decision.get("explicit_transport_override_satisfied"),
                "conflict_clarification_satisfied": decision.get("conflict_clarification_satisfied"),
                "model_calls": metrics.get("model_calls"),
                "tool_calls_executed": metrics.get("tool_calls_executed"),
                "input_tokens": metrics.get("input_tokens"),
                "output_tokens": metrics.get("output_tokens"),
                "estimated_cost_usd": metrics.get("estimated_cost_usd"),
                "reserved_cost_usd": metrics.get("reserved_cost_usd"),
                "unknown_cost_usd": metrics.get("unknown_cost_usd"),
                "latency_ms": metrics.get("latency_ms"),
                "failure_type": record.get("failure_type"),
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(buffer.getvalue(), encoding="utf-8", newline="")


def _update_ledger(bundle: dict[str, Any], result_path: Path, csv_path: Path) -> None:
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    batch = _batch_snapshot()
    batch_record = {
        "batch_id": BATCH_ID,
        "study_id": STUDY_ID,
        "cap_usd": str(BATCH_CAP_USD),
        "estimated_cost_usd": batch["estimated_cost_usd"],
        "reserved_cost_usd": batch["reserved_cost_usd"],
        "unknown_cost_usd": batch["unknown_cost_usd"],
        "remaining_cap_usd": str(
            max(
                Decimal("0"),
                BATCH_CAP_USD
                - Decimal(batch["estimated_cost_usd"])
                - Decimal(batch["reserved_cost_usd"])
                - Decimal(batch["unknown_cost_usd"]),
            )
        ),
        "attempt_count": batch["attempt_count"],
        "input_tokens": batch["input_tokens"],
        "output_tokens": batch["output_tokens"],
        "provider_request_ids_recorded": sum(
            bool(item.get("provider_request_id"))
            for record in bundle["records"]
            for item in record.get("model_call_evidence", {}).get("provider_call_identifiers", [])
        ),
        "provider_response_ids_recorded": sum(
            bool(item.get("provider_response_id"))
            for record in bundle["records"]
            for item in record.get("model_call_evidence", {}).get("provider_call_identifiers", [])
        ),
        "balance_preflight": "AVAILABLE; TWO-TIMES-BATCH-CAP CUSHION; AMOUNT NOT PERSISTED",
        "balance_postflight": (
            "AVAILABLE; AMOUNT NOT PERSISTED"
            if bundle.get("execution_balance_check_after", {}).get("checked")
            else "UNAVAILABLE; AMOUNT NOT PERSISTED"
        ),
        "billing_reconciliation": "ESTIMATED_FROM_PROVIDER_TOKEN_USAGE; NO_TRANSACTION_LEVEL_STATEMENT",
        "result_file": result_path.name,
        "result_sha256": _sha256(result_path),
        "csv_file": csv_path.name,
        "csv_sha256": _sha256(csv_path),
        "study_status": bundle["study_status"],
        "completed_runs": sum(record.get("run_status") == "completed" for record in bundle["records"]),
        "failed_runs": sum(record.get("run_status") == "failed" for record in bundle["records"]),
        "blocked_runs": sum(record.get("run_status") == "blocked" for record in bundle["records"]),
    }
    ledger.setdefault("additional_batches", []).append(batch_record)
    known = max(
        Decimal(ledger.get("cumulative_estimated_deepseek_research_usage_usd", "0")),
        Decimal(bundle["preflight"]["cumulative_baseline_estimate_usd"]),
    )
    gate_e_estimate = Decimal(batch["estimated_cost_usd"])
    gate_e_reserved = Decimal(batch["reserved_cost_usd"])
    gate_e_unknown = Decimal(batch["unknown_cost_usd"])
    cumulative = known + gate_e_estimate
    held_cumulative = cumulative + gate_e_reserved + gate_e_unknown
    ledger["cumulative_estimated_deepseek_research_usage_usd"] = str(cumulative)
    ledger["remaining_authorized_estimate_usd"] = str(max(Decimal("0"), MAX_CUMULATIVE_USD - held_cumulative))
    ledger["cumulative_reserved_cost_usd"] = str(
        Decimal(ledger.get("cumulative_reserved_cost_usd", "0")) + gate_e_reserved
    )
    ledger["cumulative_unknown_cost_usd"] = str(
        Decimal(ledger.get("cumulative_unknown_cost_usd", "0")) + gate_e_unknown
    )
    prior_max = max(
        Decimal(ledger.get("maximum_cumulative_estimate_after_gate_d_phase_cap_usd", cumulative - gate_e_estimate)),
        known,
    )
    ledger["maximum_cumulative_estimate_after_gate_e_cap_usd"] = str(
        max(
            Decimal(ledger.get("maximum_cumulative_estimate_after_gate_e_cap_usd", "0")),
            prior_max + BATCH_CAP_USD,
        )
    )
    _atomic_write(LEDGER_PATH, ledger)


def main() -> int:
    args = _arguments()
    protocol, protocol_sha, fixture = _load_protocol()
    source_sha, dirty = _git_state()
    if dirty:
        raise SystemExit("Live Gate E execution requires a clean, committed source tree.")
    configured = _settings_for_gate()
    preflight = _preflight(configured)
    if args.mode == "preflight":
        print(
            json.dumps(
                {
                    "preflight": "PASS",
                    "protocol_sha256": protocol_sha,
                    "source_git_sha": source_sha,
                    "worktree_dirty": dirty,
                    **preflight,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    output_path = args.output.resolve()
    csv_path = output_path.with_suffix(".csv")
    if output_path.exists() or csv_path.exists():
        raise SystemExit(f"Refusing to overwrite existing Gate E evidence: {output_path}")
    bundle: dict[str, Any] = {
        "study_id": STUDY_ID,
        "study_status": "LIVE_EXECUTION_IN_PROGRESS",
        "dataset_version": protocol["dataset_version"],
        "dataset_sha256": protocol_sha,
        "source_git_sha": source_sha,
        "worktree_dirty_at_start": dirty,
        "execution_mode": "LIVE_DEEPSEEK_API_WITH_SYNTHETIC_MEMORY_AND_SIMULATED_LOCAL_TRAVEL_TOOLS",
        "model_provider": "DEEPSEEK_API",
        "model_identifier": MODEL_NAME,
        "pricing_version": PRICING_VERSION,
        "api_credential_recorded": False,
        "api_base_recorded": False,
        "deepseek_workbench_accessed": False,
        "provider_retries": 0,
        "batch_id": BATCH_ID,
        "batch_budget_cap_usd": str(BATCH_CAP_USD),
        "per_run_budget_cap_usd": str(PER_RUN_CAP_USD),
        "maximum_output_tokens": MAX_OUTPUT_TOKENS,
        "memory_summary_prompt_limit_chars": MAX_MEMORY_SUMMARY_CHARS,
        "maximum_model_calls": MAX_MODEL_CALLS,
        "planned_run_count": len(_planned_arms(protocol)),
        "preflight": preflight,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "records": [],
        "stopping_reason": None,
    }
    _atomic_write(output_path, bundle)
    stop = False
    try:
        for case in protocol["memory_cases"]:
            if stop:
                break
            for record, should_stop in _iter_memory_case(protocol, case, fixture, configured):
                bundle["records"].append(record)
                bundle["database_batch_ledger_after"] = _batch_snapshot()
                bundle["updated_at"] = datetime.now(timezone.utc).isoformat()
                _atomic_write(output_path, bundle)
                if should_stop:
                    stop = True
                    bundle["stopping_reason"] = (
                        "Stopped after an incomplete, unauditable, failed, pending, or unknown-cost arm. "
                        "No retry was made."
                    )
                    break
                if int(bundle["database_batch_ledger_after"]["attempt_count"]) >= MAX_MODEL_CALLS:
                    stop = True
                    bundle["stopping_reason"] = "Registered maximum model-call count reached."
                    break
        if not stop:
            for case in protocol["multiagent_cases"]:
                if stop:
                    break
                for strategy_id in protocol["multiagent_patterns"]:
                    record, should_stop = _multiagent_run(case, strategy_id, configured)
                    bundle["records"].append(record)
                    bundle["database_batch_ledger_after"] = _batch_snapshot()
                    bundle["updated_at"] = datetime.now(timezone.utc).isoformat()
                    _atomic_write(output_path, bundle)
                    if should_stop:
                        stop = True
                        bundle["stopping_reason"] = (
                            "Stopped after an incomplete, unauditable, failed, pending, or unknown-cost arm. "
                            "No retry was made."
                        )
                        break
                    if int(bundle["database_batch_ledger_after"]["attempt_count"]) >= MAX_MODEL_CALLS:
                        stop = True
                        bundle["stopping_reason"] = "Registered maximum model-call count reached."
                        break
    except Exception as exc:
        stop = True
        bundle["runner_error_type"] = exc.__class__.__name__
        bundle["stopping_reason"] = "Stopped after a runner or database error. No retry was made."
    if stop:
        completed_keys = {_arm_key(record) for record in bundle["records"]}
        for planned in _planned_arms(protocol):
            if _arm_key(planned) in completed_keys:
                continue
            bundle["records"].append(
                {
                    **planned,
                    "run_status": "blocked",
                    "blocked_reason": bundle["stopping_reason"],
                    "model_call_evidence": {"model_calls": 0},
                    "metrics": {
                        "model_calls": 0,
                        "tool_calls_executed": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "estimated_cost_usd": "0.000000",
                        "reserved_cost_usd": "0.000000",
                        "unknown_cost_usd": "0.000000",
                        "latency_ms": 0,
                    },
                }
            )
        _atomic_write(output_path, bundle)

    bundle["study_status"] = "PARTIAL_STOPPED" if stop else "COMPLETED"
    bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
    bundle["database_batch_ledger_after"] = _batch_snapshot()
    try:
        post_balance, _post_balance_equivalent = _balance_check(
            configured,
            batch_cap_usd=BATCH_CAP_USD,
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
    bundle["billing_reconciliation"] = "ESTIMATED_FROM_PROVIDER_TOKEN_USAGE; NO_TRANSACTION_LEVEL_STATEMENT"
    bundle["analysis"] = _aggregate(bundle["records"])
    _write_csv(csv_path, bundle["records"])
    bundle["csv_file"] = csv_path.name
    bundle["csv_sha256"] = _sha256(csv_path)
    _atomic_write(output_path, bundle)
    _update_ledger(bundle, output_path, csv_path)
    print(
        json.dumps(
            {
                "study_status": bundle["study_status"],
                "results_file": str(output_path),
                "csv_file": str(csv_path),
                "batch_ledger": bundle["database_batch_ledger_after"],
                "records": len(bundle["records"]),
                "stopping_reason": bundle["stopping_reason"],
                "balance_after_available": bundle["execution_balance_check_after"].get("available", False),
                "balance_amount_printed": False,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not stop else 2


if __name__ == "__main__":
    raise SystemExit(main())
