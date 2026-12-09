"""Prepare honest offline synthetic trajectories for a future training-contract audit."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def scenario(index: int, split: str) -> dict[str, Any]:
    # The private split seed is only for reproducibility. No answer key is stored.
    budget = [45, 90, 35, 70][index % 4]
    drive_limit = [120, 180, 80][index % 3]
    missing = index % 7 == 0
    excluded_requested = index % 5 == 0
    required_cost = None if missing else (40 if index % 2 == 0 else 55)
    if excluded_requested:
        required_cost = 40 if not missing else None
    required_drive = 60 if not missing else None
    return {
        "split": split,
        "index": index,
        "budget_limit": budget,
        "daily_drive_limit_minutes": drive_limit,
        "required_place": "Harbor Walk",
        "required_cost": required_cost,
        "required_drive_minutes": required_drive,
        "excluded_place": "Old Museum" if excluded_requested else None,
        "cost_observation_complete": not missing,
    }


def validate_candidate(state: dict[str, Any], candidate: dict[str, Any] | None) -> dict[str, Any]:
    if not state["cost_observation_complete"]:
        return {"status": "unknown", "hard_violations": [], "unknown_fields": ["required_cost", "required_drive_minutes"]}
    if candidate is None:
        can_afford = state["required_cost"] is not None and state["required_cost"] <= state["budget_limit"]
        return {"status": "infeasible" if not can_afford else "incorrect_abstention",
                "hard_violations": [], "unknown_fields": []}
    violations = []
    if candidate["place"] == state["excluded_place"] and state["excluded_place"]:
        violations.append("excluded_place")
    if candidate["cost"] > state["budget_limit"]:
        violations.append("budget")
    if candidate["drive_minutes"] > state["daily_drive_limit_minutes"]:
        violations.append("driving_limit")
    return {"status": "invalid" if violations else "feasible",
            "hard_violations": violations, "unknown_fields": []}


def independent_reward(validation: dict[str, Any], complete: bool) -> tuple[float, str]:
    if validation["hard_violations"]:
        return -1.0, "hard_constraint_violation"
    if validation["status"] == "feasible":
        return 0.85, "validated_feasible_candidate"
    if validation["status"] == "infeasible":
        return 0.7, "correct_infeasibility"
    if validation["status"] == "unknown" and not complete and validation["unknown_fields"]:
        return 0.5, "unknown_preserved"
    return -0.25, "incorrect_abstention_or_missing_evidence"


def make_record(index: int, split: str) -> dict[str, Any]:
    state = scenario(index, split)
    state_bytes = canonical(state)
    scenario_hash = sha(state_bytes)
    observations = {
        "required_place": state["required_place"],
        "required_cost": state["required_cost"],
        "required_drive_minutes": state["required_drive_minutes"],
        "cost_observation_complete": state["cost_observation_complete"],
        "notice": "synthetic deterministic fixture; no external API data",
    }
    if not state["cost_observation_complete"]:
        action = {"type": "preserve_unknown", "fields": ["required_cost", "required_drive_minutes"]}
        candidate = None
    elif state["excluded_place"] and index % 10 == 0:
        action = {"type": "select_fixture_model_candidate"}
        candidate = {"place": state["excluded_place"], "cost": 20, "drive_minutes": 30}
    elif state["required_cost"] > state["budget_limit"]:
        action = {"type": "report_infeasible"}
        candidate = None
    else:
        action = {"type": "select_required_place"}
        candidate = {"place": state["required_place"], "cost": state["required_cost"],
                     "drive_minutes": state["required_drive_minutes"]}
    validation = validate_candidate(state, candidate)
    reward, explanation = independent_reward(validation, state["cost_observation_complete"])
    return {
        "trajectory_id": f"offline-{split}-{index:03d}",
        "scenario_hash": scenario_hash,
        "state": state,
        "allowed_tools": ["fixture_cost_lookup", "fixture_route_lookup", "independent_validator"],
        "visible_observations": observations,
        "action": action,
        "candidate": candidate,
        "validation_result": validation,
        "reward": reward,
        "reward_explanation": explanation,
        "terminal_status": validation["status"],
        "dataset_split": split,
        "trajectory_provenance": "scripted synthetic fixture; no LLM-generated action or hidden reasoning",
    }


def build_dataset() -> dict[str, Any]:
    split_config = {"train": 32, "development": 12, "sealed_evaluation": 12}
    offset = 0
    splits: dict[str, list[dict[str, Any]]] = {}
    for name, count in split_config.items():
        splits[name] = [make_record(offset + index, name) for index in range(count)]
        offset += count
    hashes = [{row["scenario_hash"] for row in rows} for rows in splits.values()]
    overlap = sum(len(hashes[i] & hashes[j]) for i in range(len(hashes)) for j in range(i + 1, len(hashes)))
    if overlap:
        raise ValueError("scenario hash overlap between dataset splits")
    return {
        "schema_version": 1,
        "dataset_type": "SYNTHETIC_OFFLINE_POLICY_TRAJECTORIES",
        "training_status": "PREPARED_NOT_SUBMITTED_TO_AGENT_LIGHTNING",
        "split_counts": split_config,
        "split_hashes": {name: sha(canonical(rows)) for name, rows in splits.items()},
        "scenario_hash_overlap_count": overlap,
        "splits": splits,
        "excluded_fields": ["token_ids", "log_probabilities", "hidden_reasoning", "provider_credentials"],
        "eligibility_notice": "These deterministic fixture records are not native Agent Lightning LM training trajectories.",
    }


def write_dataset(output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    dataset = build_dataset()
    encoded = canonical(dataset) + b"\n"
    destination = output_dir.parent / "data" / "agent_lightning_synthetic_trajectories.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(encoded)
    all_rows = [row for split in dataset["splits"].values() for row in split]
    return {
        "dataset_type": dataset["dataset_type"],
        "trajectory_count": len(all_rows),
        "split_counts": dataset["split_counts"],
        "split_hashes": dataset["split_hashes"],
        "scenario_hash_overlap_count": dataset["scenario_hash_overlap_count"],
        "dataset_sha256": sha(encoded.rstrip(b"\n")),
        "reward_by_split": {name: round(sum(row["reward"] for row in rows) / len(rows), 4)
                            for name, rows in dataset["splits"].items()},
        "validation_statuses": {status: sum(row["validation_result"]["status"] == status for row in all_rows)
                                for status in sorted({row["validation_result"]["status"] for row in all_rows})},
        "token_ids_present": any("token_ids" in row for row in all_rows),
        "log_probabilities_present": any("log_probabilities" in row for row in all_rows),
        "native_training_eligible": False,
        "path": "data/agent_lightning_synthetic_trajectories.json",
    }
