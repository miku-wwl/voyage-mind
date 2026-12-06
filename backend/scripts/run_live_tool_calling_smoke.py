from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from app.api.services import run_agent_task
from app.config.settings import settings
from app.domain.schemas import TripRequest
from app.persistence.db import SessionLocal
from app.persistence.models import (
    AgentEvent,
    AgentRun,
    ModelCallAttempt,
    ToolCallRecord,
    Trip,
    TripRevision,
)

STUDY_ID = "live-tool-calling-smoke-v1"
PROMPT_VERSION = "voyagemind-single-agent-v1"
EXPECTED_DATASET_SHA256 = "272cbe192658c9cf72dc2387c546b2708d3daea387f2e8372800a30e06bf6a82"
MAX_PER_RUN_USD = Decimal("0.20")
MAX_BATCH_USD = Decimal("1.00")
MAX_OUTPUT_TOKENS = 1200
MAX_STEPS = 12
MAX_TOOL_CALLS = 8
LIVE_MODEL_CANDIDATE = "gpt-6-luna"
LIVE_API_BASE = "https://api.openai.com/v1"
LIVE_BATCH_PREFIX = "voyagemind-v1.1-smoke-"
DATASET_PATH = Path(__file__).parents[1] / "app" / "evaluation" / "datasets" / "live-tool-calling-smoke-v1.json"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the preregistered VoyageMind tool-calling pilot in fixture or explicitly authorized live mode."
    )
    parser.add_argument("--mode", choices=("fixture", "live"), default="fixture")
    parser.add_argument(
        "--approved-batch-budget-usd",
        type=Decimal,
        help="Explicitly approved API spend for this pilot batch; required in live mode and capped at USD 1.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Evidence JSON path. Defaults to a unique file under the ignored repository work/ directory.",
    )
    return parser.parse_args()


def _git_state() -> tuple[str, bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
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
    return commit, dirty


def _load_dataset() -> tuple[dict[str, Any], str]:
    raw = DATASET_PATH.read_bytes()
    dataset = json.loads(raw)
    dataset_sha256 = hashlib.sha256(raw).hexdigest()
    if dataset.get("dataset_version") != STUDY_ID or dataset.get("study_status") != "REGISTERED_NOT_EXECUTED":
        raise ValueError("The registered live smoke dataset does not match the expected study protocol.")
    if dataset_sha256 != EXPECTED_DATASET_SHA256:
        raise ValueError("The registered smoke dataset changed; create and review a new protocol version first.")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("The registered live smoke dataset has no cases.")
    return dataset, dataset_sha256


def _validate_mode(mode: str, approved_budget: Decimal | None, dirty: bool) -> bool:
    if mode == "fixture":
        if settings.model_provider != "FIXTURE_MODEL" or settings.model_mode != "FIXTURE_MODEL":
            raise ValueError("Fixture mode requires VOYAGEMIND_MODEL_PROVIDER=FIXTURE_MODEL.")
        if settings.max_cost_usd != 0 or settings.max_batch_cost_usd != 0:
            raise ValueError("Fixture mode requires both model cost caps to remain USD 0.")
        if approved_budget is not None:
            raise ValueError("Do not supply a paid budget approval for fixture mode.")
        return False

    if approved_budget is None or not Decimal("0") < approved_budget <= MAX_BATCH_USD:
        raise ValueError("Live mode requires --approved-batch-budget-usd greater than USD 0 and at most USD 1.00.")
    if dirty:
        raise ValueError("Live mode requires a clean, committed worktree so every run has an exact source SHA.")
    if settings.model_provider != "OPENAI_COMPATIBLE" or settings.model_mode != "LIVE_MODEL":
        raise ValueError("Live mode requires an explicitly configured OPENAI_COMPATIBLE LIVE_MODEL provider.")
    if not settings.api_key or settings.api_base != LIVE_API_BASE:
        raise ValueError("The preregistered live pilot requires an API key and the official OpenAI API base URL.")
    if settings.model_name != LIVE_MODEL_CANDIDATE:
        raise ValueError("The model differs from the preregistered candidate; update and version the protocol first.")
    if settings.max_cost_usd <= 0 or settings.max_cost_usd > MAX_PER_RUN_USD:
        raise ValueError("VOYAGEMIND_MAX_COST_USD must be positive and no more than USD 0.20 per run.")
    if (
        settings.max_batch_cost_usd <= 0
        or settings.max_batch_cost_usd > MAX_BATCH_USD
        or settings.max_batch_cost_usd > approved_budget
    ):
        raise ValueError("VOYAGEMIND_MAX_BATCH_COST_USD must fit both the USD 1 pilot cap and the approved amount.")
    if not settings.budget_batch_id.startswith(LIVE_BATCH_PREFIX):
        raise ValueError(f"VOYAGEMIND_BUDGET_BATCH_ID must use the dedicated {LIVE_BATCH_PREFIX!r} prefix.")
    if (
        settings.max_output_tokens > MAX_OUTPUT_TOKENS
        or settings.max_steps > MAX_STEPS
        or settings.max_tool_calls > MAX_TOOL_CALLS
        or settings.timeout_seconds > 60
    ):
        raise ValueError("Live smoke runtime limits must not exceed the preregistered caps.")
    if (
        settings.model_input_usd_per_million_tokens is None
        or settings.model_output_usd_per_million_tokens is None
        or not settings.model_pricing_version
    ):
        raise ValueError("A versioned input/output price card is required before live requests.")
    return True


def _should_stop_live_batch(captured: dict[str, Any]) -> bool:
    return (
        captured.get("run_status") != "completed"
        or Decimal(str(captured.get("unknown_cost_usd", "0"))) > 0
        or Decimal(str(captured.get("reserved_cost_usd", "0"))) > 0
    )


def _create_run(request: TripRequest, case_id: str) -> tuple[UUID, UUID]:
    request_data = request.model_dump(mode="json")
    with SessionLocal() as session:
        trip = Trip(
            title=request.goal[:200],
            status="draft",
            archived=False,
            current_revision=1,
            request_json=request_data,
            itinerary_json=None,
        )
        session.add(trip)
        session.flush()
        session.add(
            TripRevision(
                trip_id=trip.id,
                revision_number=1,
                request_json=request_data,
                itinerary_json=None,
                reason=f"{STUDY_ID}:{case_id}",
            )
        )
        run = AgentRun(
            trip_id=trip.id,
            trip_revision=1,
            strategy="SINGLE_AGENT_LANGGRAPH",
            model_provider=settings.model_provider,
            model_name=settings.model_name,
            model_budget_cap_usd=(
                settings.max_cost_usd if settings.model_provider == "OPENAI_COMPATIBLE" else Decimal("0")
            ),
            budget_batch_id=settings.budget_batch_id,
            status="queued",
            tool_call_count=0,
            cancel_requested=False,
        )
        session.add(run)
        session.flush()
        session.add(
            AgentEvent(
                run_id=run.id,
                event_type="run.queued",
                node="research_smoke",
                message="Preregistered tool-calling smoke case queued.",
                data_json={
                    "study_id": STUDY_ID,
                    "scenario_id": case_id,
                    "evidence_mode": "LIVE_MODEL" if settings.model_provider == "OPENAI_COMPATIBLE" else "OFFLINE_FIXTURE",
                },
            )
        )
        session.commit()
        return run.id, trip.id


def _capture_run(run_id: UUID) -> dict[str, Any]:
    with SessionLocal() as session:
        run = session.get(AgentRun, run_id)
        if run is None:
            raise RuntimeError("The research run disappeared before its evidence was collected.")
        events = session.scalars(
            select(AgentEvent).where(AgentEvent.run_id == run_id).order_by(AgentEvent.created_at, AgentEvent.id)
        ).all()
        tool_calls = session.scalars(
            select(ToolCallRecord)
            .where(ToolCallRecord.run_id == run_id)
            .order_by(ToolCallRecord.created_at, ToolCallRecord.id)
        ).all()
        model_attempts = session.scalars(
            select(ModelCallAttempt).where(ModelCallAttempt.run_id == run_id).order_by(ModelCallAttempt.created_at)
        ).all()
        return {
            "run_id": str(run.id),
            "trip_id": str(run.trip_id),
            "model_provider": run.model_provider,
            "model_identifier": run.model_name,
            "run_status": run.status,
            "tool_call_count": run.tool_call_count,
            "latency_ms": run.latency_ms,
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
            "estimated_cost_usd": str(run.estimated_cost_usd) if run.estimated_cost_usd is not None else None,
            "reserved_cost_usd": str(run.reserved_cost_usd),
            "unknown_cost_usd": str(run.unknown_cost_usd),
            "model_budget_cap_usd": str(run.model_budget_cap_usd),
            "budget_batch_id": run.budget_batch_id,
            "failure_reason": run.failure_reason,
            "final_result": run.final_result_json,
            "independent_validation": run.validation_json,
            "tool_calls": [
                {
                    "name": call.name,
                    "arguments": call.arguments_json,
                    "output_summary": call.output_summary,
                    "status": call.status,
                    "duration_ms": call.duration_ms,
                    "data_mode": call.data_mode,
                    "source": call.source_json,
                    "created_at": call.created_at.isoformat(),
                }
                for call in tool_calls
            ],
            "model_call_attempts": [
                {
                    "attempt_id": str(attempt.id),
                    "call_kind": attempt.call_kind,
                    "model_identifier": attempt.model_name,
                    "pricing_version": attempt.pricing_version,
                    "input_token_estimate": attempt.input_token_estimate,
                    "input_tokens": attempt.input_tokens,
                    "output_tokens": attempt.output_tokens,
                    "output_token_limit": attempt.output_token_limit,
                    "reserved_cost_usd": str(attempt.reserved_cost_usd),
                    "estimated_cost_usd": str(attempt.estimated_cost_usd)
                    if attempt.estimated_cost_usd is not None
                    else None,
                    "status": attempt.status,
                    "failure_type": attempt.failure_type,
                }
                for attempt in model_attempts
            ],
            "events": [
                {
                    "event_id": str(event.id),
                    "event_type": event.event_type,
                    "node": event.node,
                    "message": event.message,
                    "data": event.data_json or {},
                    "created_at": event.created_at.isoformat(),
                }
                for event in events
            ],
            "provider_request_ids": [
                value
                for event in events
                if isinstance(event.data_json, dict)
                and isinstance((value := event.data_json.get("provider_request_id")), str)
            ],
            "provider_billing_reconciliation": "NOT_AVAILABLE_PENDING_PROVIDER_STATEMENT",
        }


def _write_bundle(output_path: Path, bundle: dict[str, Any]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    temporary_path.replace(output_path)


def main() -> int:
    args = _arguments()
    try:
        source_sha, worktree_dirty = _git_state()
        live_mode = _validate_mode(args.mode, args.approved_batch_budget_usd, worktree_dirty)
        dataset, dataset_sha = _load_dataset()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Preflight blocked: {exc}", file=sys.stderr)
        return 2

    run_group_id = str(uuid4())
    output_path = args.output or (REPO_ROOT / "work" / f"{STUDY_ID}-{run_group_id}.json")
    if not output_path.is_absolute():
        output_path = (REPO_ROOT / output_path).resolve()
    if output_path.exists():
        print(f"Refusing to overwrite existing evidence: {output_path}", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    bundle: dict[str, Any] = {
        "study_id": STUDY_ID,
        "dataset_version": dataset["dataset_version"],
        "dataset_sha256": dataset_sha,
        "prompt_version": PROMPT_VERSION,
        "protocol_status": dataset["study_status"],
        "run_group_id": run_group_id,
        "started_at": now,
        "finished_at": None,
        "execution_mode": "LIVE_MODEL" if live_mode else "OFFLINE_FIXTURE",
        "live_model_validation": "OBSERVED_NOT_YET_EVALUATED" if live_mode else "NOT_TESTED",
        "analysis_status": "NOT_EVALUATED",
        "source_git_sha": source_sha,
        "worktree_dirty_at_start": worktree_dirty,
        "model_provider": settings.model_provider,
        "model_identifier": settings.model_name,
        "pricing_version": settings.model_pricing_version if live_mode else None,
        "api_key_recorded": False,
        "api_base_recorded": False,
        "per_run_budget_cap_usd": str(settings.max_cost_usd),
        "batch_budget_cap_usd": str(settings.max_batch_cost_usd),
        "approved_batch_budget_usd": str(args.approved_batch_budget_usd)
        if args.approved_batch_budget_usd is not None
        else "0",
        "input_price_usd_per_million_tokens": str(settings.model_input_usd_per_million_tokens)
        if live_mode
        else None,
        "output_price_usd_per_million_tokens": str(settings.model_output_usd_per_million_tokens)
        if live_mode
        else None,
        "case_records": [],
        "stopping_reason": None,
    }
    _write_bundle(output_path, bundle)

    cases = dataset["cases"]
    for index, case in enumerate(cases):
        case_id = case["id"]
        if bundle["stopping_reason"]:
            bundle["case_records"].append(
                {"scenario_id": case_id, "outcome_status": "BLOCKED", "reason": bundle["stopping_reason"]}
            )
            continue
        try:
            request = TripRequest.model_validate(case["request"])
            run_id, trip_id = _create_run(request, case_id)
            run_agent_task(
                str(run_id),
                str(trip_id),
                research_simulation=case.get("simulation") or None,
            )
            captured = _capture_run(run_id)
            captured["scenario_id"] = case_id
            captured["dataset_case_status"] = case["status"]
            captured["outcome_status"] = "NOT_TESTED" if not live_mode else "NOT_EVALUATED"
            captured["expected_controls"] = case["expected_controls"]
            bundle["case_records"].append(captured)
            if live_mode and _should_stop_live_batch(captured):
                bundle["stopping_reason"] = (
                    f"Run {case_id} did not complete cleanly or has unknown/pending cost; "
                    "later calls stopped for safety."
                )
        except Exception as exc:
            bundle["case_records"].append(
                {"scenario_id": case_id, "outcome_status": "FAILED", "error_type": exc.__class__.__name__}
            )
            bundle["stopping_reason"] = f"Harness failed while recording case {case_id}; later calls stopped."
        bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
        _write_bundle(output_path, bundle)

    bundle["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write_bundle(output_path, bundle)
    evidence_sha = hashlib.sha256(output_path.read_bytes()).hexdigest()
    print(
        json.dumps(
            {
                "study_id": STUDY_ID,
                "execution_mode": bundle["execution_mode"],
                "case_count": len(bundle["case_records"]),
                "live_model_validation": bundle["live_model_validation"],
                "output": str(output_path),
                "sha256": evidence_sha,
                "stopping_reason": bundle["stopping_reason"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
