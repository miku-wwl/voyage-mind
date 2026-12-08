from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.domain.schemas import TripRequest
from app.planning.optimizer import (
    ACTIVITY_COST_MINOR,
    NoFeasiblePlan,
    optimize_itinerary,
    validate_itinerary,
)
from app.tools.simulated_environment import (
    CITY_POINTS,
    route_options,
    simulated_accommodation,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "research" / "results" / "v1.1.0" / "closure-2026-12-08"
PROTOCOL_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_PROTOCOL.json"
CHALLENGE_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_INPUT.json"
ANSWER_KEY_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_ANSWER_KEY.json"
INPUT_AUDIT_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_INPUT_AUDIT.json"
PREDICTION_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_PREDICTIONS.json"
RESULT_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_RESULTS.json"
CONSTRUCTION_AUDIT_PATH = RESULTS_DIR / "PROSPECTIVE_CHALLENGE_SET_V1_1_CONSTRUCTION_AUDIT.json"


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path.name}.")
    return value


def _write_json(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    return _sha256(path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_diff(source_sha: str) -> str:
    return subprocess.run(
        [
            "git",
            "-C",
            str(REPO_ROOT),
            "diff",
            "--name-only",
            source_sha,
            "--",
            "backend/app/planning/optimizer.py",
            "backend/app/planning/assessment.py",
            "backend/app/domain/schemas.py",
            "backend/app/tools/simulated_environment.py",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _validate_sample_size(protocol: dict[str, Any]) -> None:
    if (
        protocol.get("generation", {}).get("sample_size") != 24
        or protocol.get("evaluation", {}).get("sample_size") != 24
    ):
        raise ValueError("The registered prospective sample size must remain 24.")


def _load_protocol() -> dict[str, Any]:
    protocol = _read_json(PROTOCOL_PATH)
    if protocol.get("protocol_id") != "PROSPECTIVE_CHALLENGE_SET_V1_1":
        raise ValueError("Unexpected prospective challenge protocol.")
    _validate_sample_size(protocol)
    if protocol.get("source_sha") != protocol.get("candidate", {}).get("source_sha"):
        raise ValueError("The frozen candidate source SHA differs from the registered source SHA.")
    changed = _git_diff(str(protocol["source_sha"]))
    if changed:
        raise RuntimeError(
            "Frozen candidate planning files changed after registration: " + changed
        )
    return protocol


def _public_case(case_id: str, request: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "information_condition": "STATIC_REFERENCE_AND_SYNTHETIC_COST_FIXTURES",
        "request": request,
    }


def _answer_case(
    case_id: str,
    expected_outcome: str,
    *,
    feasible_witness: list[str] | None = None,
    infeasibility_proof: dict[str, Any] | None = None,
) -> dict[str, Any]:
    answer: dict[str, Any] = {"case_id": case_id, "expected_outcome": expected_outcome}
    if feasible_witness is not None:
        answer["independent_feasible_witness_city_ids"] = feasible_witness
    if infeasibility_proof is not None:
        answer["independent_infeasibility_proof"] = infeasibility_proof
    return answer


def _request(
    *,
    rng: random.Random,
    case_index: int,
    origin: str,
    destination: str,
    expected_days: int,
    budget_total_minor: int,
    max_daily_driving_minutes: int,
    travellers: int | None = None,
    excluded: str | None = None,
) -> dict[str, Any]:
    start = date(2027, 5, 1) + timedelta(days=case_index * 3 + rng.randrange(0, 3))
    destination_name = CITY_POINTS[destination]["name"]
    excluded_places = [CITY_POINTS[excluded]["name"]] if excluded else []
    return {
        "goal": (
            f"Build a {expected_days}-day New Zealand driving itinerary from "
            f"{CITY_POINTS[origin]['name']} to {destination_name}. Follow the structured limits."
        ),
        "origin": CITY_POINTS[origin]["name"],
        "destination": destination_name,
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=expected_days - 1)).isoformat(),
        "travellers": travellers if travellers is not None else rng.randint(1, 4),
        "currency": "NZD",
        "budget_total_minor": budget_total_minor,
        "transportation": "driving",
        "planning_strategy": "SINGLE_AGENT_LANGGRAPH",
        "travel_style": rng.choice(["balanced", "scenic", "relaxed"]),
        "accommodation_preference": "flexible",
        "max_daily_driving_minutes": max_daily_driving_minutes,
        "must_visit": [destination_name],
        "excluded_places": excluded_places,
    }


def _eligible_pairs(rng: random.Random) -> list[tuple[str, str]]:
    keys = list(CITY_POINTS)
    pairs = [(origin, destination) for origin in keys for destination in keys if origin != destination]
    rng.shuffle(pairs)
    return pairs


def _minimum_budget_bound(
    origin: str, destination: str, days: int, travellers: int
) -> dict[str, int]:
    direct = route_options(
        CITY_POINTS[origin]["name"], CITY_POINTS[destination]["name"], "driving"
    )
    nightly_costs = [
        int(simulated_accommodation(CITY_POINTS[city]["name"], 1, 1)[0]["nightly_cost_minor"])
        for city in CITY_POINTS
    ]
    minimum_nightly = min(nightly_costs)
    activity_total = ACTIVITY_COST_MINOR * days
    lower_bound = int(direct["estimated_cost_minor"]) + minimum_nightly * (days - 1) + activity_total
    return {
        "direct_transfer_cost_minor": int(direct["estimated_cost_minor"]),
        "minimum_nightly_accommodation_cost_minor": minimum_nightly,
        "nights": days - 1,
        "activity_cost_minor_per_day": ACTIVITY_COST_MINOR,
        "days": days,
        "minimum_required_budget_minor": lower_bound,
    }


def generate_challenge(protocol: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(int(protocol["generation"]["seed"]))
    pairs = _eligible_pairs(rng)
    feasible: list[tuple[str, str, int]] = []
    budget_infeasible: list[tuple[str, str, int, dict[str, int]]] = []
    route_infeasible: list[tuple[str, str, int, int]] = []
    excluded_infeasible: list[tuple[str, str, int]] = []
    for origin, destination in pairs:
        days = rng.choice([2, 3, 4])
        route = route_options(CITY_POINTS[origin]["name"], CITY_POINTS[destination]["name"], "driving")
        duration = int(route["duration_minutes"])
        if route["availability_status"] != "UNAVAILABLE" and duration <= 540 and len(feasible) < 12:
            feasible.append((origin, destination, days))
        if (
            route["availability_status"] != "UNAVAILABLE"
            and 2 <= duration <= 601
            and len(route_infeasible) < 4
        ):
            route_infeasible.append((origin, destination, days, duration - 1))
        if len(budget_infeasible) < 4 and duration <= 600:
            proof = _minimum_budget_bound(origin, destination, days, travellers=1)
            if proof["minimum_required_budget_minor"] > 100:
                budget_infeasible.append((origin, destination, days, proof))
        if len(excluded_infeasible) < 4:
            excluded_infeasible.append((origin, destination, days))
        if (
            len(feasible) == 12
            and len(route_infeasible) == 4
            and len(budget_infeasible) == 4
            and len(excluded_infeasible) == 4
        ):
            break
    if (len(feasible), len(budget_infeasible), len(route_infeasible), len(excluded_infeasible)) != (
        12,
        4,
        4,
        4,
    ):
        raise RuntimeError("The registered task constructor could not form its fixed sample.")

    cases: list[dict[str, Any]] = []
    answer_rows: list[dict[str, Any]] = []
    case_number = 1
    for origin, destination, days in feasible:
        case_id = f"challenge-{case_number:02d}"
        direct = route_options(CITY_POINTS[origin]["name"], CITY_POINTS[destination]["name"], "driving")
        limit = min(600, int(direct["duration_minutes"]) + 45)
        request = _request(
            rng=rng,
            case_index=case_number,
            origin=origin,
            destination=destination,
            expected_days=days,
            budget_total_minor=1_000_000,
            max_daily_driving_minutes=limit,
            excluded=rng.choice([key for key in CITY_POINTS if key not in {origin, destination}]),
        )
        witness = [destination] * days
        cases.append(_public_case(case_id, request))
        answer_rows.append(_answer_case(case_id, "FEASIBLE", feasible_witness=witness))
        case_number += 1

    for origin, destination, days, proof in budget_infeasible:
        case_id = f"challenge-{case_number:02d}"
        budget = proof["minimum_required_budget_minor"] - 1
        request = _request(
            rng=rng,
            case_index=case_number,
            origin=origin,
            destination=destination,
            expected_days=days,
            budget_total_minor=budget,
            max_daily_driving_minutes=600,
            travellers=1,
        )
        proof.update({"budget_total_minor": budget, "reason": "HARD_BUDGET_BELOW_PROVEN_LOWER_BOUND"})
        cases.append(_public_case(case_id, request))
        answer_rows.append(_answer_case(case_id, "INFEASIBLE", infeasibility_proof=proof))
        case_number += 1

    for origin, destination, days, max_drive in route_infeasible:
        case_id = f"challenge-{case_number:02d}"
        direct = route_options(CITY_POINTS[origin]["name"], CITY_POINTS[destination]["name"], "driving")
        request = _request(
            rng=rng,
            case_index=case_number,
            origin=origin,
            destination=destination,
            expected_days=days,
            budget_total_minor=1_000_000,
            max_daily_driving_minutes=max_drive,
        )
        proof = {
            "reason": "REQUIRED_FIRST_TRANSFER_EXCEEDS_DAILY_LIMIT",
            "direct_transfer_minutes": int(direct["duration_minutes"]),
            "max_daily_driving_minutes": max_drive,
        }
        cases.append(_public_case(case_id, request))
        answer_rows.append(_answer_case(case_id, "INFEASIBLE", infeasibility_proof=proof))
        case_number += 1

    for origin, destination, days in excluded_infeasible:
        case_id = f"challenge-{case_number:02d}"
        request = _request(
            rng=rng,
            case_index=case_number,
            origin=origin,
            destination=destination,
            expected_days=days,
            budget_total_minor=1_000_000,
            max_daily_driving_minutes=600,
            excluded=destination,
        )
        proof = {
            "reason": "REQUESTED_DESTINATION_IS_EXCLUDED",
            "destination_city_id": destination,
        }
        cases.append(_public_case(case_id, request))
        answer_rows.append(_answer_case(case_id, "INFEASIBLE", infeasibility_proof=proof))
        case_number += 1

    rng.shuffle(cases)
    challenge = {
        "dataset_id": protocol["protocol_id"],
        "protocol_sha256": _sha256(PROTOCOL_PATH),
        "source_sha": protocol["source_sha"],
        "challenge_count": len(cases),
        "ground_truth_included": False,
        "cases": cases,
    }
    answer_key = {
        "dataset_id": protocol["protocol_id"] + "_ANSWER_KEY",
        "protocol_sha256": _sha256(PROTOCOL_PATH),
        "challenge_sha256": "POPULATED_AFTER_PUBLIC_CHALLENGE_WRITE",
        "answers": answer_rows,
    }
    _audit_constructions(challenge, answer_key)
    return challenge, answer_key


def _audit_constructions(challenge: dict[str, Any], answer_key: dict[str, Any]) -> dict[str, Any]:
    """Check task witnesses and proofs without calling the candidate solver."""
    cases = {row["case_id"]: row for row in challenge["cases"]}
    answers = {row["case_id"]: row for row in answer_key["answers"]}
    if cases.keys() != answers.keys() or len(cases) != 24:
        raise ValueError("The constructive evidence does not cover the fixed challenge set.")
    counts = {"FEASIBLE_WITNESS": 0, "BUDGET_PROOF": 0, "ROUTE_PROOF": 0, "EXCLUSION_PROOF": 0}
    for case_id, case in cases.items():
        request = TripRequest.model_validate(case["request"])
        answer = answers[case_id]
        witness = answer.get("independent_feasible_witness_city_ids")
        if witness is not None:
            if len(witness) != request.days:
                raise ValueError(f"Feasible witness length is invalid for {case_id}.")
            if CITY_POINTS[witness[-1]]["name"] != request.destination:
                raise ValueError(f"Feasible witness misses the destination for {case_id}.")
            previous = request.origin
            total_minor = 0
            for city_id in witness:
                if city_id not in CITY_POINTS or CITY_POINTS[city_id]["name"] in request.excluded_places:
                    raise ValueError(f"Feasible witness violates destination scope for {case_id}.")
                city = CITY_POINTS[city_id]["name"]
                route = route_options(previous, city, request.transportation)
                if route["availability_status"] == "UNAVAILABLE":
                    raise ValueError(f"Feasible witness contains an unavailable route for {case_id}.")
                if (
                    request.max_daily_driving_minutes is not None
                    and route["duration_minutes"] > request.max_daily_driving_minutes
                ):
                    raise ValueError(f"Feasible witness exceeds the travel limit for {case_id}.")
                total_minor += int(route["estimated_cost_minor"]) + ACTIVITY_COST_MINOR
                previous = city
            nightly = int(
                simulated_accommodation(
                    CITY_POINTS[witness[0]]["name"], 1, request.travellers
                )[0]["nightly_cost_minor"]
            )
            total_minor += nightly * max(0, request.days - 1)
            if total_minor > int(request.budget_total_minor or 0):
                raise ValueError(f"Feasible witness exceeds the hard budget for {case_id}.")
            counts["FEASIBLE_WITNESS"] += 1
            continue

        proof = answer.get("independent_infeasibility_proof", {})
        reason = proof.get("reason")
        if reason == "HARD_BUDGET_BELOW_PROVEN_LOWER_BOUND":
            direct = route_options(request.origin or "", request.destination or "", request.transportation)
            minimum_nightly = min(
                int(simulated_accommodation(city["name"], 1, request.travellers)[0]["nightly_cost_minor"])
                for city in CITY_POINTS.values()
            )
            lower_bound = (
                int(direct["estimated_cost_minor"])
                + minimum_nightly * max(0, request.days - 1)
                + ACTIVITY_COST_MINOR * request.days
            )
            if lower_bound != proof.get("minimum_required_budget_minor"):
                raise ValueError(f"Budget proof lower bound differs for {case_id}.")
            if (request.budget_total_minor or 0) >= lower_bound:
                raise ValueError(f"Budget proof does not contradict the request for {case_id}.")
            counts["BUDGET_PROOF"] += 1
        elif reason == "REQUIRED_FIRST_TRANSFER_EXCEEDS_DAILY_LIMIT":
            direct = route_options(request.origin or "", request.destination or "", request.transportation)
            if (
                direct["duration_minutes"] != proof.get("direct_transfer_minutes")
                or request.max_daily_driving_minutes is None
                or direct["duration_minutes"] <= request.max_daily_driving_minutes
            ):
                raise ValueError(f"Route proof does not contradict the request for {case_id}.")
            counts["ROUTE_PROOF"] += 1
        elif reason == "REQUESTED_DESTINATION_IS_EXCLUDED":
            if request.destination not in request.excluded_places:
                raise ValueError(f"Exclusion proof does not match the request for {case_id}.")
            counts["EXCLUSION_PROOF"] += 1
        else:
            raise ValueError(f"No recognized constructive proof is registered for {case_id}.")
    expected = {"FEASIBLE_WITNESS": 12, "BUDGET_PROOF": 4, "ROUTE_PROOF": 4, "EXCLUSION_PROOF": 4}
    if counts != expected:
        raise ValueError("The challenge case mix differs from the frozen protocol.")
    return {"status": "PASS", "candidate_execution_started": False, "audited_evidence_counts": counts}


def _run_candidate(
    challenge: dict[str, Any], protocol: dict[str, Any], prediction_path: Path
) -> dict[str, Any]:
    prediction_artifact: dict[str, Any] = {
        "status": "CANDIDATE_EXECUTION_IN_PROGRESS",
        "protocol_sha256": _sha256(PROTOCOL_PATH),
        "challenge_sha256": _sha256(CHALLENGE_PATH),
        "source_sha": protocol["source_sha"],
        "candidate": protocol["candidate"]["strategy_id"],
        "model_calls": 0,
        "ground_truth_read": False,
        "processed_count": 0,
        "predictions": [],
    }
    _write_json(prediction_path, prediction_artifact)
    for case in challenge["cases"]:
        request = TripRequest.model_validate(case["request"])
        try:
            itinerary = optimize_itinerary(request)
            checks = validate_itinerary(request, itinerary.days, itinerary.total_budget_minor)
            prediction = (
                {
                    "case_id": case["case_id"],
                    "reported_outcome": (
                        "FEASIBLE"
                        if itinerary.solver_outcome in {"OPTIMAL", "FEASIBLE"}
                        else itinerary.solver_outcome
                    ),
                    "solver_status": itinerary.solver_status,
                    "selected_city_ids": [
                        next(key for key, city in CITY_POINTS.items() if city["name"] == day.city)
                        for day in itinerary.days
                    ],
                    "independent_checks": [check.model_dump(mode="json") for check in checks],
                    "hard_constraint_violations": [
                        check.name for check in checks if not check.passed
                    ],
                    "total_budget_minor": itinerary.total_budget_minor,
                }
            )
        except NoFeasiblePlan as error:
            prediction = (
                {
                    "case_id": case["case_id"],
                    "reported_outcome": error.outcome,
                    "solver_status": None,
                    "selected_city_ids": [],
                    "independent_checks": [check.model_dump(mode="json") for check in error.checks],
                    "hard_constraint_violations": [
                        check.name for check in error.checks if not check.passed
                    ],
                    "total_budget_minor": None,
                }
            )
        except Exception as error:
            prediction_artifact.update(
                {
                    "status": "PARTIAL_CANDIDATE_EXECUTION_FAILED",
                    "failure_case_id": case["case_id"],
                    "failure_type": error.__class__.__name__,
                }
            )
            _write_json(prediction_path, prediction_artifact)
            raise RuntimeError(
                "Candidate execution failed; recorded predictions are preserved and this set must not be replayed."
            ) from None
        prediction_artifact["predictions"].append(prediction)
        prediction_artifact["processed_count"] = len(prediction_artifact["predictions"])
        _write_json(prediction_path, prediction_artifact)
    prediction_artifact["status"] = "CANDIDATE_EXECUTION_COMPLETE"
    _write_json(prediction_path, prediction_artifact)
    return prediction_artifact


def _score(predictions: dict[str, Any], answer_key: dict[str, Any]) -> dict[str, Any]:
    answers = {row["case_id"]: row for row in answer_key["answers"]}
    if len(answers) != len(predictions["predictions"]):
        raise ValueError("Prediction and answer-key sample counts differ.")
    scored = []
    for prediction in predictions["predictions"]:
        answer = answers[prediction["case_id"]]
        outcome_correct = prediction["reported_outcome"] == answer["expected_outcome"]
        proof_present = "independent_infeasibility_proof" in answer
        feasible_validator_passed = not prediction["hard_constraint_violations"]
        independent_validation_passed = (
            feasible_validator_passed
            if answer["expected_outcome"] == "FEASIBLE"
            else proof_present and not prediction["selected_city_ids"]
        )
        scored.append(
            {
                "case_id": prediction["case_id"],
                "expected_outcome": answer["expected_outcome"],
                "reported_outcome": prediction["reported_outcome"],
                "outcome_correct": outcome_correct,
                "independent_validation_passed": independent_validation_passed,
                "task_success": outcome_correct and independent_validation_passed,
                "constructive_evidence_present": (
                    "independent_feasible_witness_city_ids" in answer
                    or proof_present
                ),
            }
        )
    return {
        "scored_cases": len(scored),
        "task_successes": sum(row["task_success"] for row in scored),
        "task_success_rate": sum(row["task_success"] for row in scored) / len(scored),
        "outcome_accuracy": sum(row["outcome_correct"] for row in scored) / len(scored),
        "independent_validation_pass_rate": sum(
            row["independent_validation_passed"] for row in scored
        )
        / len(scored),
        "by_expected_outcome": {
            expected: {
                "count": sum(row["expected_outcome"] == expected for row in scored),
                "successes": sum(
                    row["task_success"] and row["expected_outcome"] == expected for row in scored
                ),
            }
            for expected in ("FEASIBLE", "INFEASIBLE")
        },
        "case_results": scored,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and run the frozen prospective challenge set.")
    parser.add_argument("--mode", choices=("generate", "evaluate"), required=True)
    args = parser.parse_args()
    protocol = _load_protocol()

    if args.mode == "generate":
        if any(
            path.exists()
            for path in (
                CHALLENGE_PATH,
                ANSWER_KEY_PATH,
                INPUT_AUDIT_PATH,
                CONSTRUCTION_AUDIT_PATH,
                PREDICTION_PATH,
                RESULT_PATH,
            )
        ):
            raise SystemExit("Prospective challenge outputs already exist; refusing regeneration.")
        challenge, answer_key = generate_challenge(protocol)
        if len(challenge["cases"]) != protocol["generation"]["sample_size"]:
            raise SystemExit("Generated challenge sample size differs from the frozen protocol.")
        challenge_sha256 = _write_json(CHALLENGE_PATH, challenge)
        answer_key["challenge_sha256"] = challenge_sha256
        answer_sha256 = _write_json(ANSWER_KEY_PATH, answer_key)
        audit = _audit_constructions(challenge, answer_key)
        audit.update(
            {
                "protocol_sha256": _sha256(PROTOCOL_PATH),
                "challenge_sha256": challenge_sha256,
                "answer_key_sha256": answer_sha256,
            }
        )
        _write_json(CONSTRUCTION_AUDIT_PATH, audit)
        print(json.dumps({"status": "GENERATED_ONCE", "cases": 24, "challenge_sha256": challenge_sha256, "answer_key_sha256": answer_sha256}, sort_keys=True))
        return

    if not CHALLENGE_PATH.exists() or not ANSWER_KEY_PATH.exists():
        raise SystemExit("Generate and freeze the challenge set before evaluation.")
    if PREDICTION_PATH.exists() or RESULT_PATH.exists():
        raise SystemExit("Candidate execution has already started; refusing replay or overwrite.")
    challenge = _read_json(CHALLENGE_PATH)
    if challenge.get("ground_truth_included") is not False or len(challenge.get("cases", [])) != 24:
        raise SystemExit("The challenge input is malformed or contains hidden outcomes.")
    if challenge.get("protocol_sha256") != _sha256(PROTOCOL_PATH):
        raise SystemExit("The public challenge dataset does not match the frozen protocol.")
    validation_errors = []
    for case in challenge["cases"]:
        try:
            TripRequest.model_validate(case["request"])
        except Exception as error:
            validation_errors.append(
                {"case_id": case.get("case_id"), "error_type": error.__class__.__name__}
            )
    input_audit = {
        "protocol_sha256": _sha256(PROTOCOL_PATH),
        "challenge_sha256": _sha256(CHALLENGE_PATH),
        "status": "PASS" if not validation_errors else "FAILED_SCHEMA_PREFLIGHT",
        "case_count": len(challenge["cases"]),
        "validated_count": len(challenge["cases"]) - len(validation_errors),
        "candidate_execution_started": False,
        "validation_errors": validation_errors,
    }
    _write_json(INPUT_AUDIT_PATH, input_audit)
    if validation_errors:
        raise SystemExit("Challenge input schema preflight failed; the candidate was not run.")
    predictions = _run_candidate(challenge, protocol, PREDICTION_PATH)
    prediction_sha256 = _sha256(PREDICTION_PATH)
    answer_key = _read_json(ANSWER_KEY_PATH)
    if answer_key.get("challenge_sha256") != _sha256(CHALLENGE_PATH):
        raise SystemExit("The hidden answer key does not match the frozen challenge input.")
    metrics = _score(predictions, answer_key)
    result = {
        "status": "COMPLETED_PROSPECTIVE_GENERATED_EVALUATION",
        "protocol_sha256": _sha256(PROTOCOL_PATH),
        "challenge_sha256": _sha256(CHALLENGE_PATH),
        "answer_key_sha256": _sha256(ANSWER_KEY_PATH),
        "prediction_sha256": prediction_sha256,
        "source_sha": protocol["source_sha"],
        "strategy_id": protocol["candidate"]["strategy_id"],
        "information_condition": "STATIC_REFERENCE_AND_SYNTHETIC_COST_FIXTURES",
        "model_calls": 0,
        "human_blind_review": "NOT_EXECUTED",
        "metrics": metrics,
    }
    result_sha256 = _write_json(RESULT_PATH, result)
    print(json.dumps({"status": result["status"], "cases": metrics["scored_cases"], "successes": metrics["task_successes"], "task_success_rate": metrics["task_success_rate"], "result_sha256": result_sha256}, sort_keys=True))


if __name__ == "__main__":
    main()
