from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.learning_schemas import (
    ExperienceComparison,
    ExperienceRetrieval,
    ExperienceReview,
    PolicyEvaluation,
    PolicyTraining,
)
from app.evaluation.datasets import ALLOWED_DATASETS, dataset_sha256, load_dataset
from app.learning.agent_lightning import build_agent_lightning_handoff
from app.learning.policy import (
    FIXED_STRATEGY,
    STRATEGIES,
    rule_based_strategy,
    train_category_router,
)
from app.learning.reward import REWARD_VERSION, REWARD_WEIGHTS
from app.persistence.db import get_db
from app.persistence.models import EvaluationResult, EvaluationRun, ExperienceRecord, LearnedPolicy

router = APIRouter(prefix="/learning", tags=["agent-learning"])


def _experience_response(row: ExperienceRecord) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "experience_type": row.experience_type,
        "dataset_version": row.dataset_version,
        "dataset_sha256": row.dataset_sha256,
        "scenario_id": row.scenario_id,
        "split": row.split,
        "task_category": row.task_category,
        "strategy": row.strategy,
        "outcome": row.outcome,
        "reward_value": float(row.reward_value) if row.reward_value is not None else None,
        "failure_category": row.failure_category,
        "tool_sequence": row.tool_sequence_json,
        "provenance": row.provenance_json,
        "review_status": row.review_status,
        "origin": row.origin,
        "created_at": row.created_at.isoformat(),
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
    }


def _policy_response(row: LearnedPolicy) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "dataset_version": row.dataset_version,
        "dataset_sha256": row.dataset_sha256,
        "algorithm": row.algorithm,
        "status": row.status,
        "training_split": row.training_split,
        "training_run_ids": row.training_run_ids_json,
        "source_git_sha": row.source_git_sha,
        "policy": row.policy_json,
        "created_at": row.created_at.isoformat(),
    }


def _scoreable_train_runs(run_ids: list[UUID], session: Session) -> tuple[list[EvaluationRun], str, str]:
    runs = session.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(run_ids))).all()
    by_id = {row.id: row for row in runs}
    if len(by_id) != len(run_ids):
        raise HTTPException(404, detail="One or more evaluation runs were not found")
    ordered = [by_id[run_id] for run_id in run_ids]
    if any(row.status != "completed" for row in ordered):
        raise HTTPException(409, detail="All policy training runs must be completed")
    if {row.strategy for row in ordered} != set(STRATEGIES):
        raise HTTPException(422, detail="Provide exactly one completed run for each supported strategy")
    versions = {row.dataset_version for row in ordered}
    hashes = {(row.summary_json or {}).get("dataset_sha256") for row in ordered}
    revisions = {(row.manifest_json or {}).get("source_git_sha") for row in ordered}
    if len(versions) != 1 or len(hashes) != 1 or None in hashes:
        raise HTTPException(422, detail="Policy runs must use one dataset version and content hash")
    if len(revisions) != 1:
        raise HTTPException(422, detail="Policy runs must use the same source revision")
    version = next(iter(versions))
    if version not in ALLOWED_DATASETS or next(iter(hashes)) != dataset_sha256(version):
        raise HTTPException(409, detail="The evaluation dataset hash does not match the current frozen dataset")
    return ordered, version, str(next(iter(hashes)))


def _rows_by_strategy(runs: list[EvaluationRun], session: Session, split: str) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        rows = session.scalars(
            select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run.id)
        ).all()
        selected: list[dict[str, Any]] = []
        for row in rows:
            metrics = row.metrics_json or {}
            if str(metrics.get("split", "")).upper() == split and metrics.get("scorable_offline", False):
                selected.append({"scenario_id": row.scenario_id, "success": row.success, "metrics": metrics})
        result[run.strategy] = selected
    return result


def _approved_experiences(session: Session, version: str, digest: str, category: str | None = None) -> list[ExperienceRecord]:
    statement = select(ExperienceRecord).where(
        ExperienceRecord.dataset_version == version,
        ExperienceRecord.dataset_sha256 == digest,
        ExperienceRecord.split == "TRAIN",
        ExperienceRecord.review_status == "APPROVED",
        ExperienceRecord.origin == "OFFLINE_EVALUATOR",
    )
    if category is not None:
        statement = statement.where(ExperienceRecord.task_category == category)
    return list(session.scalars(statement.order_by(ExperienceRecord.created_at.asc())).all())


def _recommend_from_experience(rows: list[ExperienceRecord]) -> str:
    rewards: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.reward_value is not None:
            rewards[row.strategy].append(float(row.reward_value))
    if not rewards:
        return FIXED_STRATEGY
    return max(
        STRATEGIES,
        key=lambda strategy: (
            sum(rewards[strategy]) / len(rewards[strategy]) if rewards.get(strategy) else -2.0,
            strategy == FIXED_STRATEGY,
            strategy,
        ),
    )


@router.get("")
def learning_summary() -> dict[str, Any]:
    return {
        "stage": "v0.7.0-agent-learning",
        "reward_version": REWARD_VERSION,
        "reward_weights": REWARD_WEIGHTS,
        "experience_modes": ["NO_EXPERIENCE", "EXPERIENCE_RETRIEVAL", "EXPERIENCE_GUIDED_POLICY"],
        "policy_algorithm": "TABULAR_CONTEXTUAL_EMPIRICAL_REWARD_ROUTER",
        "training_split": "TRAIN",
        "evaluation_split": "VALIDATION",
        "held_out_test": "v2 SEALED; v1 OPENED",
        "held_out_test_note": (
            "planning-research-v2 held_out_test was not accessed. All 24 public "
            "planning-research-v1 held_out_test rows were exercised in fixture/deterministic "
            "product E2E after DSPy freeze; this was not blind or independent."
        ),
        "model_weight_training": "NOT_EXECUTED",
        "live_model_calls": 0,
        "source_git_sha": os.environ.get("VOYAGEMIND_SOURCE_GIT_SHA", "NOT_RECORDED"),
    }


@router.get("/experiences")
def list_experiences(session: Session = Depends(get_db)) -> dict[str, Any]:
    rows = session.scalars(select(ExperienceRecord).order_by(ExperienceRecord.created_at.desc()).limit(500)).all()
    return {"items": [_experience_response(row) for row in rows], "limit": 500}


@router.get("/policies")
def list_policies(session: Session = Depends(get_db)) -> dict[str, Any]:
    rows = session.scalars(select(LearnedPolicy).order_by(LearnedPolicy.created_at.desc()).limit(50)).all()
    return {"items": [_policy_response(row) for row in rows], "limit": 50}


@router.get("/agent-lightning/export/{evaluation_run_id}")
def export_agent_lightning_handoff(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> Response:
    run = session.get(EvaluationRun, evaluation_run_id)
    if not run:
        raise HTTPException(404, detail="Evaluation run not found")
    if run.status != "completed":
        raise HTTPException(409, detail="Only completed evaluation runs can be exported")
    if (run.manifest_json or {}).get("configuration", {}).get("selected_split") != "TRAIN":
        raise HTTPException(409, detail="Agent Lightning handoff export requires a TRAIN-only evaluation run")
    digest = (run.summary_json or {}).get("dataset_sha256")
    if not digest or digest != dataset_sha256(run.dataset_version):
        raise HTTPException(409, detail="Evaluation dataset hash does not match the frozen dataset")
    rows = session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == run.id)
        .order_by(EvaluationResult.scenario_id)
    ).all()
    handoffs: list[str] = []
    for row in rows:
        metrics = row.metrics_json or {}
        if str(metrics.get("split", "")).upper() != "TRAIN" or not metrics.get("scorable_offline", False):
            continue
        handoffs.append(
            json.dumps(
                build_agent_lightning_handoff(
                    run_id=str(run.id),
                    dataset_version=run.dataset_version,
                    dataset_sha256=digest,
                    source_git_sha=str((run.manifest_json or {}).get("source_git_sha", "NOT_RECORDED")),
                    strategy=run.strategy,
                    scenario_id=row.scenario_id,
                    metrics=metrics,
                ),
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    if not handoffs:
        raise HTTPException(422, detail="No scorable TRAIN trajectories are available")
    return Response("\n".join(handoffs) + "\n", media_type="application/x-ndjson; charset=utf-8")


@router.post("/experiences/import/{evaluation_run_id}")
def import_train_experiences(evaluation_run_id: UUID, session: Session = Depends(get_db)) -> dict[str, Any]:
    run = session.get(EvaluationRun, evaluation_run_id)
    if not run:
        raise HTTPException(404, detail="Evaluation run not found")
    if run.status != "completed":
        raise HTTPException(409, detail="Only completed evaluation runs can contribute experiences")
    if run.dataset_version not in ALLOWED_DATASETS:
        raise HTTPException(422, detail="Only versioned local research datasets can contribute experiences")
    digest = (run.summary_json or {}).get("dataset_sha256")
    if digest != dataset_sha256(run.dataset_version):
        raise HTTPException(409, detail="Evaluation dataset hash does not match the frozen dataset")
    dataset = load_dataset(run.dataset_version)
    train_ids = {
        str(scenario.get("id"))
        for scenario in dataset.get("scenarios", [])
        if str(scenario.get("split", "")).upper() == "TRAIN"
        and scenario.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE"
    }
    rows = session.scalars(select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run.id)).all()
    created = 0
    skipped = 0
    for row in rows:
        metrics = row.metrics_json or {}
        if row.scenario_id not in train_ids or str(metrics.get("split", "")).upper() != "TRAIN" or not metrics.get("scorable_offline", False):
            skipped += 1
            continue
        existing = session.scalar(
            select(ExperienceRecord).where(
                ExperienceRecord.dataset_sha256 == digest,
                ExperienceRecord.scenario_id == row.scenario_id,
                ExperienceRecord.strategy == run.strategy,
            )
        )
        if existing:
            skipped += 1
            continue
        reward = (metrics.get("reward") or {}).get("value")
        tool_calls = ((metrics.get("trajectory") or {}).get("tool_calls") or [])
        sequence = [
            {"tool": str(item.get("tool", "unknown")), "status": str(item.get("status", "unknown"))}
            for item in tool_calls
            if isinstance(item, dict)
        ]
        recovered = metrics.get("tool_failure_recovered") is True
        outcome = "SUCCESS" if row.success else "FAILURE"
        experience_type = "RECOVERY" if recovered else outcome
        session.add(
            ExperienceRecord(
                experience_type=experience_type,
                dataset_version=run.dataset_version,
                dataset_sha256=digest,
                scenario_id=row.scenario_id,
                split="TRAIN",
                task_category=str(metrics.get("category", "unknown"))[:80],
                strategy=run.strategy,
                outcome=outcome,
                reward_value=Decimal(str(reward)) if isinstance(reward, (int, float)) else None,
                failure_category=str(metrics.get("failure_category"))[:80] if metrics.get("failure_category") else None,
                tool_sequence_json=sequence,
                provenance_json={
                    "origin": "OFFLINE_EVALUATOR",
                    "evaluation_run_id": str(run.id),
                    "source_git_sha": (run.manifest_json or {}).get("source_git_sha", "NOT_RECORDED"),
                    "data_mode": "SIMULATED_DATA",
                    "scenario_id_only": True,
                },
                review_status="PENDING",
                origin="OFFLINE_EVALUATOR",
            )
        )
        created += 1
    session.commit()
    return {
        "evaluation_run_id": str(run.id),
        "dataset_version": run.dataset_version,
        "dataset_sha256": digest,
        "created": created,
        "skipped": skipped,
        "review_status": "PENDING",
        "allowed_source": "synthetic offline TRAIN scenarios only; no trip, user memory, raw request, or held-out case is imported",
    }


@router.patch("/experiences/{experience_id}/review")
def review_experience(experience_id: UUID, body: ExperienceReview, session: Session = Depends(get_db)) -> dict[str, Any]:
    row = session.get(ExperienceRecord, experience_id)
    if not row:
        raise HTTPException(404, detail="Experience record not found")
    if row.split != "TRAIN" or row.origin != "OFFLINE_EVALUATOR":
        raise HTTPException(409, detail="Only synthetic TRAIN evaluator records may be reviewed")
    row.review_status = body.review_status
    row.reviewed_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(row)
    return _experience_response(row)


@router.post("/experiences/retrieve")
def retrieve_experiences(body: ExperienceRetrieval, session: Session = Depends(get_db)) -> dict[str, Any]:
    if body.dataset_version not in ALLOWED_DATASETS:
        raise HTTPException(404, detail="Experience dataset version is not available")
    digest = dataset_sha256(body.dataset_version)
    rows = _approved_experiences(session, body.dataset_version, digest, body.task_category)
    rows.sort(key=lambda row: (float(row.reward_value) if row.reward_value is not None else -2.0), reverse=True)
    selected = rows[: body.limit]
    avoided = sorted({row.failure_category for row in rows if row.outcome == "FAILURE" and row.failure_category})
    recommendation = _recommend_from_experience(rows) if body.mode == "EXPERIENCE_GUIDED_POLICY" else None
    if body.mode == "NO_EXPERIENCE":
        selected = []
        avoided = []
    return {
        "mode": body.mode,
        "dataset_version": body.dataset_version,
        "dataset_sha256": digest,
        "task_category": body.task_category,
        "retrieved_count": len(selected),
        "experiences": [_experience_response(row) for row in selected],
        "known_failure_patterns_to_avoid": avoided if body.mode != "NO_EXPERIENCE" else [],
        "strategy_recommendation": recommendation,
        "review_filter": "APPROVED synthetic TRAIN records only",
        "held_out_test_access": "NONE",
    }


@router.post("/policies/train", status_code=201)
def train_policy(body: PolicyTraining, session: Session = Depends(get_db)) -> dict[str, Any]:
    if len(set(body.run_ids)) != len(body.run_ids):
        raise HTTPException(422, detail="run_ids must be unique")
    runs, version, digest = _scoreable_train_runs(body.run_ids, session)
    if any((run.manifest_json or {}).get("configuration", {}).get("selected_split") != "TRAIN" for run in runs):
        raise HTTPException(422, detail="Policy fitting requires runs selected on TRAIN only")
    rows = _rows_by_strategy(runs, session, "TRAIN")
    try:
        policy_data = train_category_router(rows)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    policy = LearnedPolicy(
        dataset_version=version,
        dataset_sha256=digest,
        algorithm=policy_data["algorithm"],
        status="FROZEN",
        training_split="TRAIN",
        training_run_ids_json=[str(run.id) for run in runs],
        source_git_sha=str((runs[0].manifest_json or {}).get("source_git_sha", "NOT_RECORDED")),
        policy_json=policy_data,
    )
    session.add(policy)
    session.commit()
    session.refresh(policy)
    return _policy_response(policy)


def _validation_strategy_runs(run_ids: list[UUID], session: Session, policy: LearnedPolicy) -> tuple[list[EvaluationRun], dict[str, dict[str, dict[str, Any]]]]:
    runs, version, digest = _scoreable_train_runs(run_ids, session)
    if version != policy.dataset_version or digest != policy.dataset_sha256:
        raise HTTPException(422, detail="Validation runs must match the policy dataset version and hash")
    if any((run.manifest_json or {}).get("configuration", {}).get("selected_split") != "VALIDATION" for run in runs):
        raise HTTPException(422, detail="Policy evaluation requires independent VALIDATION runs")
    strategy_rows = _rows_by_strategy(runs, session, "VALIDATION")
    matrix: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for strategy, rows in strategy_rows.items():
        for row in rows:
            matrix[row["scenario_id"]][strategy] = row
    if not matrix or any(set(rows) != set(STRATEGIES) for rows in matrix.values()):
        raise HTTPException(422, detail="Validation runs must contain the same scorable cases for all strategies")
    return runs, matrix


def _summarize_routing(name: str, rows: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    if not rows:
        return {"mode": name, "scenario_count": 0}
    rewards = [float((result["metrics"].get("reward") or {}).get("value", 0.0)) for _, result in rows]
    tools = [float(result["metrics"].get("tool_call_count", 0) or 0) for _, result in rows]
    return {
        "mode": name,
        "scenario_count": len(rows),
        "task_success_rate": round(sum(bool(result["success"]) for _, result in rows) / len(rows), 4),
        "mean_reward": round(sum(rewards) / len(rewards), 4),
        "hard_constraint_violation_count": sum(bool(result["metrics"].get("hard_constraint_violation")) for _, result in rows),
        "mean_tool_calls": round(sum(tools) / len(tools), 3),
        "strategy_counts": {strategy: sum(selected == strategy for selected, _ in rows) for strategy in STRATEGIES},
    }


@router.post("/policies/{policy_id}/evaluate")
def evaluate_policy(policy_id: UUID, body: PolicyEvaluation, session: Session = Depends(get_db)) -> dict[str, Any]:
    policy = session.get(LearnedPolicy, policy_id)
    if not policy:
        raise HTTPException(404, detail="Learned policy not found")
    if policy.status != "FROZEN" or policy.training_split != "TRAIN":
        raise HTTPException(409, detail="Only frozen TRAIN-fitted policies can be evaluated")
    runs, matrix = _validation_strategy_runs(body.run_ids, session, policy)
    dataset = load_dataset(policy.dataset_version)
    scenarios = {
        str(item["id"]): item
        for item in dataset["scenarios"]
        if str(item.get("split", "")).upper() == "VALIDATION"
    }
    fixed_rows: list[tuple[str, dict[str, Any]]] = []
    rule_rows: list[tuple[str, dict[str, Any]]] = []
    learned_rows: list[tuple[str, dict[str, Any]]] = []
    for scenario_id, action_rows in sorted(matrix.items()):
        scenario = scenarios.get(scenario_id)
        if not scenario:
            continue
        fixed_rows.append((FIXED_STRATEGY, action_rows[FIXED_STRATEGY]))
        rule_action = rule_based_strategy(scenario)
        rule_rows.append((rule_action, action_rows[rule_action]))
        category = str(scenario.get("category", ""))
        learned_action = policy.policy_json.get("category_strategy", {}).get(category, FIXED_STRATEGY)
        if learned_action not in STRATEGIES:
            learned_action = FIXED_STRATEGY
        learned_rows.append((learned_action, action_rows[learned_action]))

    return {
        "policy_id": str(policy.id),
        "dataset_version": policy.dataset_version,
        "dataset_sha256": policy.dataset_sha256,
        "training_split": "TRAIN",
        "evaluation_split": "VALIDATION",
        "held_out_test": "SEALED",
        "validation_run_ids": [str(run.id) for run in runs],
        "comparison_type": "OFFLINE_PAIRED_REPLAY; action outcomes were previously executed on each validation scenario",
        "routers": [
            _summarize_routing("FIXED_STRATEGY", fixed_rows),
            _summarize_routing("RULE_BASED_ROUTER", rule_rows),
            _summarize_routing("LEARNED_CATEGORY_ROUTER", learned_rows),
        ],
        "policy": policy.policy_json,
        "limitations": [
            "The router is a CPU-only tabular empirical reward policy, not model-weight training.",
            "Category-level estimates use a small synthetic TRAIN split and can overfit.",
            "Paired replay selects among existing strategy outcomes; it does not execute a new adaptive agent trajectory.",
        ],
    }


@router.post("/experiences/compare")
def compare_experience_modes(body: ExperienceComparison, session: Session = Depends(get_db)) -> dict[str, Any]:
    runs, version, digest = _scoreable_train_runs(body.run_ids, session)
    if any((run.manifest_json or {}).get("configuration", {}).get("selected_split") != "VALIDATION" for run in runs):
        raise HTTPException(422, detail="Experience mode comparison requires VALIDATION only")
    matrix = _rows_by_strategy(runs, session, "VALIDATION")
    by_scenario: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for strategy, rows in matrix.items():
        for row in rows:
            by_scenario[row["scenario_id"]][strategy] = row
    if not by_scenario or any(set(rows) != set(STRATEGIES) for rows in by_scenario.values()):
        raise HTTPException(422, detail="All validation scenarios must have one outcome per strategy")
    dataset = load_dataset(version)
    scenarios = {str(item["id"]): item for item in dataset["scenarios"]}
    modes: dict[str, list[tuple[str, dict[str, Any]]]] = {name: [] for name in ("NO_EXPERIENCE", "EXPERIENCE_RETRIEVAL", "EXPERIENCE_GUIDED_POLICY")}
    retrieved = 0
    fallback = 0
    for scenario_id, strategy_results in sorted(by_scenario.items()):
        category = str(scenarios.get(scenario_id, {}).get("category", ""))
        approved = _approved_experiences(session, version, digest, category)
        modes["NO_EXPERIENCE"].append((FIXED_STRATEGY, strategy_results[FIXED_STRATEGY]))
        # Retrieval exposes prior examples but leaves action selection untouched in this replay.
        modes["EXPERIENCE_RETRIEVAL"].append((FIXED_STRATEGY, strategy_results[FIXED_STRATEGY]))
        if approved:
            retrieved += 1
            action = _recommend_from_experience(approved)
        else:
            fallback += 1
            action = FIXED_STRATEGY
        modes["EXPERIENCE_GUIDED_POLICY"].append((action, strategy_results[action]))
    return {
        "dataset_version": version,
        "dataset_sha256": digest,
        "training_evidence_split": "TRAIN",
        "evaluation_split": "VALIDATION",
        "held_out_test": "SEALED",
        "validation_run_ids": [str(run.id) for run in runs],
        "comparison_type": "OFFLINE_PAIRED_REPLAY; retrieval does not regenerate a candidate plan",
        "retrieval_filter": "APPROVED synthetic TRAIN experiences only",
        "approved_category_matches": retrieved,
        "fixed_strategy_fallback_count": fallback,
        "results": [_summarize_routing(name, rows) for name, rows in modes.items()],
        "limitations": [
            "EXPERIENCE_RETRIEVAL is retrieval-only; its frozen fixture action is unchanged by retrieved context.",
            "EXPERIENCE_GUIDED_POLICY routes using approved TRAIN experience rewards and replays the matching validation action.",
            "No user trip, personal memory, HELD_OUT_TEST scenario, live model request, or model weights enter this comparison.",
        ],
    }
