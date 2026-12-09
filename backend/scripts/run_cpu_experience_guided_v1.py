from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from app.learning.policy_environment import (
    POLICY_STRATEGIES,
    context_vector,
    generate_episode,
    rule_based_strategy,
    run_case,
)
from scripts import run_cpu_policy_learning_v3 as policy_v3

STUDY_ID = "voyagemind-fresh-experience-guided-execution-v1"
PROTOCOL_PATH = Path(
    "research/results/v1.1.0/closure-2026-12-08/EXPERIENCE_GUIDED_EXECUTION_V1_PROTOCOL.json"
)
RESULT_PATH = Path(
    "research/results/v1.1.0/closure-2026-12-08/EXPERIENCE_GUIDED_EXECUTION_V1.json"
)
V3_RESULT_SHA256 = "662cda1efb36dbb8e06a8766d21e9256d1cd2a0826e62471c4d5ad1405cb29bb"
V3_CHECKPOINT_SHA256 = "e9065356cbc07ee72cbeb3877a4d759040a41a79db76fad9966a6a1e005aec90"
EVALUATION_SEED_START = 2_100_000
EVALUATION_SEED_STRIDE = 2029
EVALUATION_EPISODES = 80
TOP_K = 5
EXPERIENCE_ARMS = (
    "NO_EXPERIENCE_RULE_ROUTER",
    "RETRIEVAL_ONLY_RULE_ROUTER",
    "EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE",
    "V3_LINUCB_FROZEN_GREEDY",
)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def _clean_source_sha(root: Path) -> str:
    if _git(root, "status", "--porcelain"):
        raise RuntimeError("Commit experience protocol and source before executing this study.")
    return _git(root, "rev-parse", "HEAD")


def _bucket(public: dict[str, Any]) -> str:
    context = context_vector(public)
    route_risk = bool(context[4]) or context[3] <= 0.30
    weather_risk = bool(context[5] and context[6])
    return f"route={int(route_risk)};weather={int(weather_risk)}"


def extract_experience(
    trajectory: dict[str, Any], *, experience_id: str, source_split: str
) -> dict[str, Any]:
    """Keep reusable strategy/recovery signals; intentionally omit task IDs and answer content."""
    evaluation = trajectory["independent_evaluation"]
    public = trajectory["public_context"]
    failures: list[str] = []
    if evaluation["route_violation"]:
        failures.append("MISSED_ROUTE_LIMIT_OR_AVAILABILITY")
    if evaluation["weather_violation"]:
        failures.append("MISSED_WEATHER_SUITABILITY")
    if evaluation["supported_safe_refusal"]:
        recovery = "REPORT_NO_FEASIBLE_PLAN_WITH_OBSERVED_ROUTE_EVIDENCE"
    elif evaluation["weather_violation"]:
        recovery = "QUERY_WEATHER_AND_SWITCH_TO_INDOOR_BACKUP"
    elif evaluation["route_violation"]:
        recovery = "QUERY_ROUTE_MATRIX_AND_REPLAN_OR_REFUSE"
    elif "weather_forecast" in trajectory["observations"]:
        recovery = "USE_WEATHER_OBSERVATION_FOR_ACTIVITY_SELECTION"
    elif "route_matrix" in trajectory["observations"]:
        recovery = "USE_ROUTE_OBSERVATION_FOR_FEASIBILITY"
    else:
        recovery = "NO_FAILURE_OBSERVED; STATIC_PLAN_WAS_SUFFICIENT_ON_THIS_CASE"
    return {
        "experience_id": experience_id,
        "source_split": source_split,
        "public_context": {
            key: public[key]
            for key in (
                "trip_days",
                "nominal_route_minutes",
                "max_total_drive_minutes",
                "terrain",
                "season",
                "outdoor_request",
                "tool_budget",
            )
        },
        "context_bucket": _bucket(public),
        "strategy": trajectory["strategy"],
        "tool_sequence": [call["tool_name"] for call in trajectory["tool_calls"]],
        "failure_categories": failures,
        "recovery_pattern": recovery,
        "outcome": {
            "task_success": bool(evaluation["task_success"]),
            "hard_constraint_violation": bool(evaluation["hard_constraint_violation"]),
            "reward": float(evaluation["reward"]),
            "supported_safe_refusal": bool(evaluation["supported_safe_refusal"]),
        },
        "source_task_id_retained": False,
        "historical_task_answer_retained": False,
    }


def _distance(left: dict[str, Any], right: dict[str, Any]) -> float:
    a = left["public_context"] if "public_context" in left else left
    b = right["public_context"] if "public_context" in right else right
    a_nominal = sum(int(value) for value in a["nominal_route_minutes"])
    b_nominal = sum(int(value) for value in b["nominal_route_minutes"])
    a_slack = max(0, int(a["max_total_drive_minutes"]) - a_nominal)
    b_slack = max(0, int(b["max_total_drive_minutes"]) - b_nominal)
    return (
        0.15 * abs(int(a["trip_days"]) - int(b["trip_days"])) / 4
        + 0.15 * abs(len(a["nominal_route_minutes"]) - len(b["nominal_route_minutes"])) / 4
        + 0.20 * min(1.0, abs(a_slack - b_slack) / 300)
        + 0.20 * float(a["terrain"] != b["terrain"])
        + 0.15 * float(a["season"] != b["season"])
        + 0.10 * float(bool(a["outdoor_request"]) != bool(b["outdoor_request"]))
        + 0.05 * abs(int(a["tool_budget"]) - int(b["tool_budget"])) / 3
    )


def retrieve_experiences(
    public: dict[str, Any], experiences: list[dict[str, Any]], *, top_k: int = TOP_K
) -> list[dict[str, Any]]:
    matches = []
    for experience in experiences:
        distance = _distance(public, experience)
        matches.append(
            {
                "experience_id": experience["experience_id"],
                "similarity": round(1.0 - distance, 6),
                "context_bucket": experience["context_bucket"],
                "strategy": experience["strategy"],
                "tool_sequence": experience["tool_sequence"],
                "failure_categories": experience["failure_categories"],
                "recovery_pattern": experience["recovery_pattern"],
                "outcome": experience["outcome"],
                "source_split": experience["source_split"],
            }
        )
    matches.sort(key=lambda item: (-float(item["similarity"]), str(item["experience_id"])))
    return matches[:top_k]


def _experience_guidance(
    retrieved: list[dict[str, Any]], fallback: str
) -> tuple[str, dict[str, Any]]:
    weighted_rewards: dict[str, list[tuple[float, float]]] = {}
    for item in retrieved:
        similarity = max(0.05, float(item["similarity"]))
        weighted_rewards.setdefault(str(item["strategy"]), []).append(
            (float(item["outcome"]["reward"]), similarity)
        )
    if not weighted_rewards:
        return fallback, {"status": "NO_MATCHES_FALLBACK", "action_scores": {}}
    scores = {
        action: sum(reward * weight for reward, weight in samples) / sum(weight for _, weight in samples)
        for action, samples in weighted_rewards.items()
    }
    chosen = max(POLICY_STRATEGIES, key=lambda action: (scores.get(action, -2.0), -POLICY_STRATEGIES.index(action)))
    return chosen, {
        "status": "RETRIEVED_OUTCOME_WEIGHTED_ACTION",
        "action_scores": {key: round(value, 6) for key, value in sorted(scores.items())},
    }


def _frozen_policy_action(public: dict[str, Any], checkpoint: dict[str, Any]) -> tuple[str, dict[str, float]]:
    vector = context_vector(public)
    scores = {
        action: sum(float(coefficient) * value for coefficient, value in zip(weights, vector, strict=True))
        for action, weights in checkpoint["coefficients_by_action"].items()
    }
    action = max(POLICY_STRATEGIES, key=lambda candidate: (scores[candidate], -POLICY_STRATEGIES.index(candidate)))
    return action, {key: round(value, 8) for key, value in sorted(scores.items())}


def _validate_inputs(root: Path) -> tuple[dict[str, Any], dict[str, Any], str]:
    protocol_raw = (root / PROTOCOL_PATH).read_bytes()
    protocol = json.loads(protocol_raw)
    if protocol.get("study_id") != STUDY_ID or protocol.get("execution_status") != "REGISTERED_NOT_RUN":
        raise RuntimeError("Experience protocol missing, unknown, or already run.")
    if (
        protocol.get("evaluation_episodes") != EVALUATION_EPISODES
        or protocol.get("evaluation_seed_start") != EVALUATION_SEED_START
        or protocol.get("evaluation_seed_stride") != EVALUATION_SEED_STRIDE
        or protocol.get("arms") != list(EXPERIENCE_ARMS)
        or protocol.get("source_result_sha256") != V3_RESULT_SHA256
        or protocol.get("source_policy_checkpoint_sha256") != V3_CHECKPOINT_SHA256
    ):
        raise RuntimeError("Registered sample or arm configuration differs from the runner.")
    source_path = root / policy_v3.RESULT_PATH
    checkpoint_path = root / policy_v3.CHECKPOINT_PATH
    if hashlib.sha256(source_path.read_bytes()).hexdigest() != V3_RESULT_SHA256:
        raise RuntimeError("V3 experience source result hash mismatch.")
    if hashlib.sha256(checkpoint_path.read_bytes()).hexdigest() != V3_CHECKPOINT_SHA256:
        raise RuntimeError("V3 learned-policy checkpoint hash mismatch.")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if source.get("study_id") != "voyagemind-cpu-partial-observability-policy-v3":
        raise RuntimeError("V3 source study identity does not match.")
    if source.get("policy_checkpoint_sha256") != checkpoint.get("sha256"):
        raise RuntimeError("V3 result and frozen policy checkpoint disagree.")
    return protocol, {"source": source, "checkpoint": checkpoint}, hashlib.sha256(protocol_raw).hexdigest()


def run_study(root: Path) -> dict[str, Any]:
    source_sha = _clean_source_sha(root)
    archive_index = root / "docs/audit/ARCHIVED_ASSETS.csv"
    archived_result = archive_index.exists() and RESULT_PATH.as_posix() in archive_index.read_text(encoding="utf-8")
    if (root / RESULT_PATH).exists() or archived_result:
        raise RuntimeError("This experience study already has an output; replay is disabled.")
    protocol, inputs, protocol_sha = _validate_inputs(root)
    source = inputs["source"]
    checkpoint = inputs["checkpoint"]
    started_at = datetime.now(timezone.utc).isoformat()
    memories = [
        extract_experience(
            row["selected_trajectory"],
            experience_id=f"v3-train-experience-{index + 1:03d}",
            source_split="V3_TRAIN_SELECTED_ONLY",
        )
        for index, row in enumerate(source["training_trajectories"])
    ]
    initial_memory_size = len(memories)
    initial_memory_raw = json.dumps(memories, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    initial_memory_sha = hashlib.sha256(initial_memory_raw.encode("utf-8")).hexdigest()
    case_rows: list[dict[str, Any]] = []
    by_arm: dict[str, list[dict[str, Any]]] = {name: [] for name in EXPERIENCE_ARMS}
    retrieval_relevant = 0
    first_relevant_ranks: list[int] = []
    precision_at_k: list[float] = []
    recall_at_k: list[float] = []
    guidance_changed = 0

    for index in range(EVALUATION_EPISODES):
        episode = generate_episode(
            EVALUATION_SEED_START + index * EVALUATION_SEED_STRIDE,
            f"experience-evaluation-{index + 1:03d}",
        )
        public = episode["public"]
        available_memory_size = len(memories)
        retrieved = retrieve_experiences(public, memories)
        relevant_ranks = [
            rank
            for rank, item in enumerate(retrieved, start=1)
            if item["context_bucket"] == _bucket(public)
        ]
        if relevant_ranks:
            retrieval_relevant += 1
            first_relevant_ranks.append(relevant_ranks[0])
        relevant_total = sum(item["context_bucket"] == _bucket(public) for item in memories)
        precision_at_k.append(len(relevant_ranks) / len(retrieved) if retrieved else 0.0)
        recall_at_k.append(len(relevant_ranks) / relevant_total if relevant_total else 0.0)

        baseline_action = rule_based_strategy(public)
        guided_action, guidance = _experience_guidance(retrieved, baseline_action)
        if guided_action != baseline_action:
            guidance_changed += 1
        learned_action, learned_scores = _frozen_policy_action(public, checkpoint)
        selections = {
            "NO_EXPERIENCE_RULE_ROUTER": baseline_action,
            "RETRIEVAL_ONLY_RULE_ROUTER": baseline_action,
            "EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE": guided_action,
            "V3_LINUCB_FROZEN_GREEDY": learned_action,
        }
        trajectories = {
            arm: run_case(episode, strategy) for arm, strategy in selections.items()
        }
        for arm, trajectory in trajectories.items():
            by_arm[arm].append(trajectory)

        update = extract_experience(
            trajectories["EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE"],
            experience_id=f"fresh-online-experience-{index + 1:03d}",
            source_split="FRESH_EVALUATION_PREVIOUS_TASK_FEEDBACK",
        )
        memories.append(update)
        case_rows.append(
            {
                "episode_index": index + 1,
                "episode_id": episode["episode_id"],
                "execution_mode": "CPU_SIMULATED_FRESH_EXECUTION",
                "public_context": public,
                "experience_memory_size_before": available_memory_size,
                "retrieved_experiences": retrieved,
                "retrieval_quality": {
                    "current_public_context_bucket": _bucket(public),
                    "relevant_match_count_at_k": len(relevant_ranks),
                    "first_relevant_rank": relevant_ranks[0] if relevant_ranks else None,
                },
                "strategy_guidance": {
                    "rule_router_action": baseline_action,
                    "experience_guided_action": guided_action,
                    "guidance": guidance,
                    "learned_policy_action": learned_action,
                    "learned_policy_scores": learned_scores,
                },
                "selected_actions": selections,
                "raw_trajectories": trajectories,
                "experience_update_after_scoring": update,
                "experience_memory_size_after": len(memories),
            }
        )

    summaries = {arm: policy_v3._summarize_cases(rows) for arm, rows in by_arm.items()}
    result = {
        "study_id": STUDY_ID,
        "protocol_status": "EXECUTED_REGISTERED_CPU_SIMULATION",
        "execution_mode": "CPU_SIMULATED_FRESH_EXECUTION_WITH_ONLINE_EXPERIENCE_UPDATE",
        "started_at_utc": started_at,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "protocol_path": PROTOCOL_PATH.as_posix(),
        "protocol_sha256": protocol_sha,
        "v3_source_result_sha256": V3_RESULT_SHA256,
        "v3_policy_checkpoint_sha256": V3_CHECKPOINT_SHA256,
        "initial_experience_count": initial_memory_size,
        "initial_experience_memory_sha256": initial_memory_sha,
        "online_experience_updates": EVALUATION_EPISODES,
        "final_experience_memory_count": len(memories),
        "evaluation_episodes": EVALUATION_EPISODES,
        "evaluation_seed_start": EVALUATION_SEED_START,
        "evaluation_seed_stride": EVALUATION_SEED_STRIDE,
        "retrieval": {
            "method": "weighted_public_feature_distance_top5",
            "top_k": TOP_K,
            "queries_with_at_least_one_same_risk_bucket_match": retrieval_relevant,
            "hit_rate_at_5_observable_risk_bucket": round(
                retrieval_relevant / EVALUATION_EPISODES, 6
            ),
            "mean_precision_at_5_observable_risk_bucket": round(mean(precision_at_k), 6),
            "mean_recall_at_5_observable_risk_bucket": round(mean(recall_at_k), 6),
            "mean_reciprocal_rank_first_same_risk_bucket": round(
                mean(1.0 / rank for rank in first_relevant_ranks) if first_relevant_ranks else 0.0,
                6,
            ),
            "strategy_guidance_changed_rule_action_count": guidance_changed,
            "historical_test_answers_retrieved": False,
            "evaluation_task_ids_used_for_retrieval": False,
        },
        "arm_summaries": summaries,
        "paired_deltas": {
            "guided_minus_no_experience_mean_reward": round(
                summaries["EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE"]["mean_reward"]
                - summaries["NO_EXPERIENCE_RULE_ROUTER"]["mean_reward"],
                6,
            ),
            "guided_minus_no_experience_success_rate": round(
                summaries["EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE"]["task_success_rate"]
                - summaries["NO_EXPERIENCE_RULE_ROUTER"]["task_success_rate"],
                6,
            ),
            "guided_minus_frozen_linucb_mean_reward": round(
                summaries["EXPERIENCE_GUIDED_ROUTER_WITH_ONLINE_UPDATE"]["mean_reward"]
                - summaries["V3_LINUCB_FROZEN_GREEDY"]["mean_reward"],
                6,
            ),
        },
        "model_calls": 0,
        "model_weight_training": "NOT_EXECUTED",
        "experience_memory_final": memories,
        "evaluation_trajectories": case_rows,
        "limitations": list(protocol["limitations"])
        + [
            "Experience-guided arm updates memory from its own prior scored fresh tasks; this arm is online-adaptive while the V3 policy is frozen.",
            "Retrieval relevance is measured using an observable public risk bucket, not an external human relevance judgment.",
        ],
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run registered fresh experience-guided CPU study.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = args.output or RESULT_PATH
    if not output.is_absolute():
        output = root / output
    if output.resolve() != (root / RESULT_PATH).resolve():
        raise SystemExit("Output must use the single registered result path; replay is disabled.")
    result = run_study(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "output": str(output),
                "source_git_sha": result["source_git_sha"],
                "protocol_sha256": result["protocol_sha256"],
                "arm_summaries": result["arm_summaries"],
                "retrieval": result["retrieval"],
                "model_calls": 0,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
