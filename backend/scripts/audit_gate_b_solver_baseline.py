from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from app.domain.schemas import TripRequest
from app.evaluation.planning_strategies import evaluate_solver_itinerary
from app.planning.optimizer import NoFeasiblePlan, optimize_itinerary
from app.tools.simulated_environment import CITY_POINTS
from scripts.run_live_planning_comparison import _eligible_city_ids

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULT_PATH = REPO_ROOT / "research" / "results" / "v1.1.0" / "PLANNING_STRATEGY_PILOT_DEEPSEEK_V3.json"
DATASET_PATH = (
    Path(__file__).parents[1]
    / "app"
    / "evaluation"
    / "datasets"
    / "planning-strategy-pilot-v1.json"
)
OUTPUT_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.1.0"
    / "PLANNING_STRATEGY_PILOT_V3_SOLVER_BASELINE_AUDIT.json"
)
EXPECTED_RESULT_SHA256 = "b5031353416e22b2f5d67791e2976777c213f68b5efd3f646b3d493941ec9de6"
EXPECTED_DATASET_SHA256 = "7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833"


def _source_revision() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _record_outcome(
    request: TripRequest,
    candidate_city_ids: list[str],
    expected: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    try:
        itinerary = optimize_itinerary(request, candidate_cities=candidate_city_ids)
    except NoFeasiblePlan as exc:
        evaluation = evaluate_solver_itinerary(
            request,
            None,
            expected,
            solver_outcome=exc.outcome,
            solver_reason=str(exc),
        )
        return (
            {
                "solver_outcome": exc.outcome,
                "task_success": evaluation["task_success"],
                "hard_constraint_violations": evaluation["hard_constraint_violations"],
                "selected_city_ids": [],
                "unknown_constraint_preservation_count": evaluation[
                    "unknown_constraint_preservation_count"
                ],
            },
            evaluation,
        )
    evaluation = evaluate_solver_itinerary(request, itinerary, expected)
    return (
        {
            "solver_outcome": itinerary.solver_outcome,
            "task_success": evaluation["task_success"],
            "hard_constraint_violations": evaluation["hard_constraint_violations"],
            "selected_city_ids": evaluation["selected_city_ids"],
            "unknown_constraint_preservation_count": evaluation[
                "unknown_constraint_preservation_count"
            ],
        },
        evaluation,
    )


def build_audit() -> dict[str, Any]:
    result_bytes = RESULT_PATH.read_bytes()
    result_sha = hashlib.sha256(result_bytes).hexdigest()
    if result_sha != EXPECTED_RESULT_SHA256:
        raise ValueError("The preserved Gate B V3 source result does not match its registered hash.")
    result = json.loads(result_bytes)
    dataset_bytes = DATASET_PATH.read_bytes()
    dataset_sha = hashlib.sha256(dataset_bytes).hexdigest()
    if dataset_sha != EXPECTED_DATASET_SHA256:
        raise ValueError("The registered Gate B dataset does not match its expected hash.")
    dataset = json.loads(dataset_bytes)
    original_records = {
        (record["scenario_id"], record["strategy_id"]): record
        for record in result["case_records"]
        if record.get("strategy_id") == "DETERMINISTIC_SOLVER"
    }

    audited_records: list[dict[str, Any]] = []
    for case in dataset["cases"]:
        request = TripRequest.model_validate(case["request"])
        facts = case.get("closed_world_facts")
        catalog = (
            list(facts.get("candidate_city_ids", []))
            if isinstance(facts, dict)
            else list(CITY_POINTS)
        )
        eligible = _eligible_city_ids(request, catalog)
        outcome, _evaluation = _record_outcome(
            request,
            eligible,
            str(case["expected_outcome"]),
        )
        original = original_records[(str(case["id"]), "DETERMINISTIC_SOLVER")]
        original_evaluation = original.get("evaluation") or {}
        audited_records.append(
            {
                "scenario_id": case["id"],
                "information_condition": case["information_condition"],
                "information_advantage_label": original.get("information_advantage_label"),
                "excluded_city_ids": sorted(
                    set(catalog) - set(eligible)
                ),
                "original_v3": {
                    "task_success": original_evaluation.get("task_success"),
                    "hard_constraint_violations": original_evaluation.get(
                        "hard_constraint_violations", []
                    ),
                    "selected_city_ids": original_evaluation.get("selected_city_ids", []),
                },
                "offline_corrected_candidate_filter": outcome,
            }
        )
    summary = {
        condition: {
            "task_count": sum(
                row["information_condition"] == condition for row in audited_records
            ),
            "task_successes": sum(
                row["information_condition"] == condition
                and row["offline_corrected_candidate_filter"]["task_success"]
                for row in audited_records
            ),
        }
        for condition in ("CLOSED_WORLD", "OPEN_WORLD")
    }
    return {
        "audit_id": "planning-strategy-pilot-v1-deterministic-baseline-audit",
        "audit_status": "OFFLINE_BASELINE_REAUDIT_NOT_NEW_LIVE_RUN",
        "study_id": result["study_id"],
        "source_result_file": str(RESULT_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "source_result_sha256": result_sha,
        "source_run_git_sha": result["source_git_sha"],
        "audit_code_git_sha": _source_revision(),
        "dataset_sha256": dataset_sha,
        "candidate_filter": "REMOVE_REQUEST_EXCLUDED_CITY_IDS_BEFORE_SOLVER",
        "external_api_calls": 0,
        "model_calls": 0,
        "travel_provider_calls": 0,
        "estimated_api_cost_usd": "0.000000",
        "summary": summary,
        "records": audited_records,
        "limitation": (
            "This offline baseline audit does not overwrite or reclassify the immutable V3 live result."
        ),
    }


def main() -> int:
    if OUTPUT_PATH.exists():
        raise SystemExit(f"Refusing to overwrite baseline audit: {OUTPUT_PATH}")
    state = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if state:
        raise SystemExit("The offline baseline audit requires a clean, committed worktree.")
    audit = build_audit()
    payload = (json.dumps(audit, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temp_path = OUTPUT_PATH.with_suffix(OUTPUT_PATH.suffix + ".tmp")
    temp_path.write_bytes(payload)
    temp_path.replace(OUTPUT_PATH)
    print(
        json.dumps(
            {
                "audit_status": audit["audit_status"],
                "source_result_sha256": audit["source_result_sha256"],
                "summary": audit["summary"],
                "model_calls": 0,
                "estimated_api_cost_usd": audit["estimated_api_cost_usd"],
                "output": str(OUTPUT_PATH),
                "output_sha256": hashlib.sha256(payload).hexdigest(),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
