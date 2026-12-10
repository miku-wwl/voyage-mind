from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    EvaluationCompare,
    EvaluationCreate,
)
from app.evaluation.datasets import ALLOWED_DATASETS, load_dataset, select_evaluation_scenarios
from app.execution.lifecycle import database_now
from app.execution.signals import notify_queued
from app.persistence.db import get_db
from app.persistence.models import (
    EvaluationResult,
    EvaluationRun,
)

router = APIRouter()


@router.get("/evaluations")
def list_evaluations(limit: int = Query(default=50, ge=1, le=100), session: Session = Depends(get_db)) -> dict[str, Any]:
    rows = session.scalars(select(EvaluationRun).order_by(EvaluationRun.started_at.desc()).limit(limit)).all()
    return {"items": [_evaluation_summary(row) for row in rows]}


@router.post("/evaluations", status_code=202)
def create_evaluation(
    body: EvaluationCreate,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.dataset_version not in ALLOWED_DATASETS:
        raise HTTPException(404, detail="Evaluation dataset version is not available")
    configuration = body.configuration
    if configuration.model_mode == "LIVE_MODEL":
        raise HTTPException(409, detail="PENDING_AUTHORIZATION: live-model evaluation requires a separately authorized API budget.")
    if configuration.tool_mode == "LIVE_READ_ONLY_DATA":
        raise HTTPException(409, detail="Live travel tools are evaluated separately and cannot be merged into planning runs.")
    if body.strategy == "LANGGRAPH_FIXTURE_AGENT":
        if configuration.model_identifier != "fixture-nz-travel-v1":
            raise HTTPException(422, detail="This evaluation currently supports fixture-nz-travel-v1 only.")
        if configuration.prompt_version != "voyagemind-single-agent-v1":
            raise HTTPException(422, detail="The selected prompt version is not implemented by this strategy.")
    try:
        dataset = load_dataset(body.dataset_version)
    except ValueError as exc:
        raise HTTPException(404, detail="Evaluation dataset version is not available") from exc
    selected = configuration.selected_split
    try:
        select_evaluation_scenarios(dataset, selected)
    except ValueError as exc:
        if "HELD_OUT_TEST is sealed" in str(exc):
            raise HTTPException(409, detail=str(exc)) from exc
        raise HTTPException(422, detail=str(exc)) from exc
    serialized = configuration.model_dump(mode="json")
    key_parts = json.dumps([body.dataset_version, body.strategy, serialized], sort_keys=True)
    lock_key = int.from_bytes(hashlib.sha256(("evaluation:" + key_parts).encode()).digest()[:8], "big", signed=True)
    session.execute(select(func.pg_advisory_xact_lock(lock_key)))
    active = session.scalar(select(EvaluationRun).where(
        EvaluationRun.execution_managed.is_(True),
        EvaluationRun.status.in_(("queued", "running")),
        EvaluationRun.dataset_version == body.dataset_version,
        EvaluationRun.strategy == body.strategy,
        EvaluationRun.manifest_json["configuration"] == serialized,
    ).limit(1))
    if active is not None:
        return _evaluation_summary(active)
    source_git_sha = os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA") or os.environ.get("GITHUB_SHA") or "NOT_RECORDED"
    evaluation = EvaluationRun(
        dataset_version=body.dataset_version,
        strategy=body.strategy,
        manifest_json={
            "configuration": serialized,
            "source_git_sha": source_git_sha,
            "status": "QUEUED",
            "budget_scope": "offline fixture/deterministic run; no live model or travel provider",
        },
        status="queued",
        execution_managed=True,
        execution_queued_at=database_now(session),
    )
    session.add(evaluation)
    session.commit()
    notify_queued()
    session.refresh(evaluation)
    return _evaluation_summary(evaluation)


@router.post("/evaluations/{evaluation_run_id}/cancel", status_code=202)
def cancel_evaluation(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    evaluation = session.get(EvaluationRun, evaluation_run_id, with_for_update=True)
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    if not evaluation.execution_managed or evaluation.status not in {"queued", "running"}:
        raise HTTPException(409, detail="Only active product evaluations can be cancelled")
    evaluation.cancel_requested = True
    if evaluation.status == "queued":
        evaluation.status = "cancelled"
        evaluation.finished_at = datetime.now(timezone.utc)
    session.commit()
    notify_queued()
    return _evaluation_summary(evaluation)


@router.get("/evaluations/{evaluation_run_id}")
def get_evaluation(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    evaluation = session.get(EvaluationRun, evaluation_run_id, with_for_update={"read": True})
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    results = session.scalars(
        select(EvaluationResult).where(EvaluationResult.evaluation_run_id == evaluation_run_id).order_by(EvaluationResult.scenario_id)
    ).all()
    payload = _evaluation_summary(evaluation)
    payload["results"] = [
        {
            "id": str(row.id),
            "scenario_id": row.scenario_id,
            "success": row.success,
            "metrics": row.metrics_json,
            "failure_details": row.failure_details,
            "latency_ms": row.latency_ms,
        }
        for row in results
    ]
    return payload


@router.get("/evaluations/{evaluation_run_id}/export.json")
def export_evaluation_json(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> JSONResponse:
    evaluation = session.get(EvaluationRun, evaluation_run_id, with_for_update={"read": True})
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    rows = session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == evaluation_run_id)
        .order_by(EvaluationResult.scenario_id)
    ).all()
    payload = _evaluation_summary(evaluation)
    payload["results"] = [
        {
            "id": str(row.id),
            "scenario_id": row.scenario_id,
            "success": row.success,
            "metrics": row.metrics_json,
            "failure_details": row.failure_details,
            "latency_ms": row.latency_ms,
        }
        for row in rows
    ]
    return JSONResponse(
        payload,
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation_run_id}.json"'},
    )


@router.get("/evaluations/{evaluation_run_id}/export.csv")
def export_evaluation_csv(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> Response:
    evaluation = session.get(EvaluationRun, evaluation_run_id, with_for_update={"read": True})
    if not evaluation:
        raise HTTPException(404, detail="Evaluation run not found")
    rows = session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == evaluation_run_id)
        .order_by(EvaluationResult.scenario_id)
    ).all()
    summary = evaluation.summary_json or {}
    stream = io.StringIO(newline="")
    fields = (
        "run_id",
        "dataset_version",
        "dataset_sha256",
        "source_git_sha",
        "strategy",
        "scenario_id",
        "success",
        "latency_ms",
        "failure_category",
        "metrics_json",
        "failure_details_json",
    )
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "run_id": str(evaluation.id),
                "dataset_version": evaluation.dataset_version,
                "dataset_sha256": summary.get("dataset_sha256", ""),
                "source_git_sha": summary.get("source_git_sha", ""),
                "strategy": evaluation.strategy,
                "scenario_id": row.scenario_id,
                "success": row.success,
                "latency_ms": row.latency_ms,
                "failure_category": row.metrics_json.get("failure_category", ""),
                "metrics_json": json.dumps(row.metrics_json, ensure_ascii=False, sort_keys=True),
                "failure_details_json": json.dumps(row.failure_details, ensure_ascii=False),
            }
        )
    return Response(
        stream.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="evaluation-{evaluation_run_id}.csv"'},
    )


@router.post("/evaluations/compare")
def compare_evaluations(body: EvaluationCompare, session: Session = Depends(get_db)) -> dict[str, Any]:
    runs = session.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(body.run_ids))).all()
    by_id = {row.id: row for row in runs}
    if len(by_id) != len(body.run_ids):
        raise HTTPException(404, detail="One or more evaluation runs were not found")
    ordered = [by_id[run_id] for run_id in body.run_ids]
    if any(row.status != "completed" for row in ordered):
        raise HTTPException(409, detail="All compared evaluation runs must be completed")
    dataset_versions = {row.dataset_version for row in ordered}
    dataset_hashes = {(row.summary_json or {}).get("dataset_sha256") for row in ordered}
    if len(dataset_versions) != 1 or len(dataset_hashes) != 1:
        raise HTTPException(422, detail="Compared runs must use the same dataset version and content hash")
    results_by_run: dict[UUID, dict[str, bool]] = {}
    total_rows_by_run: dict[UUID, int] = {}
    for run in ordered:
        rows = session.scalars(
            select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run.id)
        ).all()
        total_rows_by_run[run.id] = len(rows)
        results_by_run[run.id] = {
            row.scenario_id: row.success
            for row in rows
            if row.metrics_json.get(
                "scorable_offline",
                row.metrics_json.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE",
            )
        }
    scenario_ids = set(results_by_run[ordered[0].id])
    if not scenario_ids or any(set(results_by_run[row.id]) != scenario_ids for row in ordered[1:]):
        raise HTTPException(422, detail="Compared runs must contain the same non-empty scorable scenario set")
    baseline = ordered[0]
    baseline_results = results_by_run[baseline.id]
    comparisons = []
    for candidate in ordered[1:]:
        candidate_results = results_by_run[candidate.id]
        improved = sum(not baseline_results[scenario_id] and candidate_results[scenario_id] for scenario_id in scenario_ids)
        regressed = sum(baseline_results[scenario_id] and not candidate_results[scenario_id] for scenario_id in scenario_ids)
        comparisons.append(
            {
                "baseline_run_id": str(baseline.id),
                "candidate_run_id": str(candidate.id),
                "baseline_strategy": baseline.strategy,
                "candidate_strategy": candidate.strategy,
                "scenario_count": len(scenario_ids),
                "total_scenario_count": total_rows_by_run[baseline.id],
                "scored_scenario_count": len(scenario_ids),
                "baseline_task_success_rate": round(sum(baseline_results.values()) / len(scenario_ids), 4),
                "candidate_task_success_rate": round(sum(candidate_results.values()) / len(scenario_ids), 4),
                "task_success_rate_delta": round((sum(candidate_results.values()) - sum(baseline_results.values())) / len(scenario_ids), 4),
                "paired_improvements": improved,
                "paired_regressions": regressed,
                "paired_ties": len(scenario_ids) - improved - regressed,
            }
        )
    return {
        "dataset_version": ordered[0].dataset_version,
        "dataset_sha256": next(iter(dataset_hashes)),
        "comparison_type": "DESCRIPTIVE_PAIRED_SCENARIO_COMPARISON",
        "statistical_significance": "NOT_COMPUTED",
        "scenario_count": len(scenario_ids),
        "scored_scenario_count": len(scenario_ids),
        "runs": [
            {
                "id": str(row.id),
                "strategy": row.strategy,
                "summary": row.summary_json,
                "configuration": (row.manifest_json or {}).get("configuration", {}),
            }
            for row in ordered
        ],
        "comparisons_to_first_run": comparisons,
    }


def _evaluation_summary(row: EvaluationRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_version": row.dataset_version,
        "strategy": row.strategy,
        "status": row.status,
        "execution_attempt": row.execution_attempt,
        "recovery_status": row.recovery_status,
        "execution_failure_kind": row.execution_failure_kind,
        "execution_queued_at": row.execution_queued_at.isoformat() if row.execution_queued_at else None,
        "execution_claimed_at": row.execution_claimed_at.isoformat() if row.execution_claimed_at else None,
        "execution_deadline_at": row.execution_deadline_at.isoformat() if row.execution_deadline_at else None,
        "cancel_requested": row.cancel_requested,
        "manifest": row.manifest_json,
        "summary": row.summary_json,
        "failure_reason": row.failure_reason,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }
