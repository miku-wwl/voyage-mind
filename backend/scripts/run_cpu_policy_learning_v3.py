from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from app.learning.contextual_bandit import LinUCB, _solve
from app.learning.policy_environment import (
    POLICY_FEATURES,
    POLICY_STRATEGIES,
    SimulatedToolbox,
    context_vector,
    execute_strategy,
    generate_episode,
    independently_evaluate,
    rule_based_strategy,
)

STUDY_ID = "voyagemind-cpu-partial-observability-policy-v3"
PROTOCOL_PATH = Path(
    "research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V3_PROTOCOL.json"
)
RESULT_PATH = Path("research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V3.json")
CHECKPOINT_PATH = Path("research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V3_CHECKPOINT.json")
TRAIN_SEED_START = 410_000
EVALUATION_SEED_START = 910_000
TRAIN_SEED_STRIDE = 997
EVALUATION_SEED_STRIDE = 1597
TRAINING_EPISODES = 180
EVALUATION_EPISODES = 80
EXPLORATION_ALPHA = 0.65


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def _clean_source_sha(root: Path) -> str:
    if _git(root, "status", "--porcelain"):
        raise RuntimeError("Commit source and protocol changes before executing this study.")
    return _git(root, "rev-parse", "HEAD")


def _episode_bucket(public: dict[str, Any]) -> str:
    context = context_vector(public)
    route_risk = bool(context[4]) or context[3] <= 0.30
    weather_risk = bool(context[5] and context[6])
    return f"route={int(route_risk)};weather={int(weather_risk)}"


def _train_empirical_router(rows: list[dict[str, Any]]) -> dict[str, Any]:
    samples: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        samples[str(row["context_bucket"])][str(row["strategy"])].append(
            float(row["independent_evaluation"]["reward"])
        )
    mapping: dict[str, str] = {}
    means: dict[str, dict[str, float]] = {}
    counts: dict[str, dict[str, int]] = {}
    for bucket, by_strategy in sorted(samples.items()):
        action_means = {action: mean(rewards) for action, rewards in by_strategy.items()}
        mapping[bucket] = max(
            POLICY_STRATEGIES,
            key=lambda action: (action_means.get(action, -2.0), action == "STATIC_DETERMINISTIC"),
        )
        means[bucket] = {key: round(value, 6) for key, value in sorted(action_means.items())}
        counts[bucket] = {key: len(value) for key, value in sorted(by_strategy.items())}
    return {
        "algorithm": "TRAIN_SPLIT_CONTEXT_BUCKET_EMPIRICAL_REWARD_ROUTER",
        "training_context_buckets": mapping,
        "training_mean_rewards": means,
        "training_support": counts,
        "fallback_strategy": "STATIC_DETERMINISTIC",
        "evaluation_labels_used": False,
    }


def _policy_weights(policy: LinUCB) -> dict[str, list[float]]:
    state = policy.summary()["arms"]
    return {
        action: [round(value, 12) for value in _solve(arm["design_matrix"], arm["reward_vector"])]
        for action, arm in state.items()
    }


def _summarize_cases(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"n": 0}
    metrics = [row["independent_evaluation"] for row in rows]
    return {
        "n": len(rows),
        "mean_reward": round(mean(float(item["reward"]) for item in metrics), 6),
        "task_success_rate": round(mean(float(item["task_success"]) for item in metrics), 6),
        "hard_constraint_violation_rate": round(
            mean(float(item["hard_constraint_violation"]) for item in metrics), 6
        ),
        "supported_safe_refusal_rate": round(
            mean(float(item["supported_safe_refusal"]) for item in metrics), 6
        ),
        "mean_tool_calls": round(mean(len(row["tool_calls"]) for row in rows), 6),
        "mean_resource_cost_units": round(mean(float(row["resource_cost_units"]) for row in rows), 6),
        "mean_effective_latency_units": round(
            mean(float(row["effective_latency_units"]) for row in rows), 6
        ),
        "action_counts": {
            action: sum(row["strategy"] == action for row in rows) for action in POLICY_STRATEGIES
        },
    }


def _validate_protocol(root: Path) -> tuple[dict[str, Any], str]:
    path = root / PROTOCOL_PATH
    if not path.is_file():
        raise RuntimeError(f"Registered protocol missing: {PROTOCOL_PATH.as_posix()}")
    raw = path.read_bytes()
    protocol = json.loads(raw)
    if protocol.get("study_id") != STUDY_ID or protocol.get("execution_status") != "REGISTERED_NOT_RUN":
        raise RuntimeError("Protocol is unknown, already run, or has not been preregistered.")
    if protocol.get("actions") != list(POLICY_STRATEGIES):
        raise RuntimeError("Registered action list does not match the executable strategies.")
    if protocol.get("training_episodes") != TRAINING_EPISODES or protocol.get("evaluation_episodes") != EVALUATION_EPISODES:
        raise RuntimeError("Registered sample size does not match the runner.")
    if (
        protocol.get("training_seed_start") != TRAIN_SEED_START
        or protocol.get("evaluation_seed_start") != EVALUATION_SEED_START
        or protocol.get("train_seed_stride") != TRAIN_SEED_STRIDE
        or protocol.get("evaluation_seed_stride") != EVALUATION_SEED_STRIDE
    ):
        raise RuntimeError("Registered seed ranges do not match the runner.")
    algorithm = protocol.get("algorithm", {})
    if (
        algorithm.get("name") != "DISJOINT_LINUCB"
        or algorithm.get("exploration_alpha") != EXPLORATION_ALPHA
        or algorithm.get("ridge") != 1.0
        or protocol.get("reward_version") != "voyagemind-partial-observability-reward-v3"
    ):
        raise RuntimeError("Registered optimizer or reward definition does not match the runner.")
    return protocol, hashlib.sha256(raw).hexdigest()


def run_study(root: Path) -> dict[str, Any]:
    source_sha = _clean_source_sha(root)
    if (root / RESULT_PATH).exists() or (root / CHECKPOINT_PATH).exists():
        raise RuntimeError("This registered experiment already has an output; replay is disabled.")
    protocol, protocol_sha = _validate_protocol(root)
    started_at = datetime.now(timezone.utc).isoformat()
    policy = LinUCB(
        actions=POLICY_STRATEGIES,
        dimension=len(POLICY_FEATURES),
        alpha=EXPLORATION_ALPHA,
        ridge=1.0,
    )
    training_rows: list[dict[str, Any]] = []
    exploration_count = 0

    for index in range(TRAINING_EPISODES):
        episode = generate_episode(
            TRAIN_SEED_START + index * TRAIN_SEED_STRIDE, f"train-{index + 1:03d}"
        )
        context = context_vector(episode["public"])
        if index < len(POLICY_STRATEGIES):
            action = POLICY_STRATEGIES[index]
            decision_scores: list[dict[str, Any]] = []
            exploration_reason = "ROUND_ROBIN_ACTION_COVERAGE"
        else:
            action, decision_scores = policy.choose(context)
            selected_score = next(item for item in decision_scores if item["action"] == action)
            top_mean = max(float(item["estimated_reward"]) for item in decision_scores)
            is_exploration = float(selected_score["estimated_reward"]) + 1e-9 < top_mean
            exploration_count += int(is_exploration)
            exploration_reason = "UCB_BONUS_OVER_GREEDY_MEAN" if is_exploration else "GREEDY_ESTIMATE"

        selected = _run_one(episode, action)
        policy.update(action, context, float(selected["independent_evaluation"]["reward"]))
        counterfactuals = {
            strategy: _run_one(episode, strategy) for strategy in POLICY_STRATEGIES if strategy != action
        }
        oracle_reward = max(
            [float(selected["independent_evaluation"]["reward"])]
            + [float(row["independent_evaluation"]["reward"]) for row in counterfactuals.values()]
        )
        training_rows.append(
            {
                "episode_index": index + 1,
                "episode_id": episode["episode_id"],
                "strategy": action,
                "context_vector": context,
                "context_bucket": _episode_bucket(episode["public"]),
                "decision_scores": decision_scores,
                "exploration_reason": exploration_reason,
                "selected_trajectory": selected,
                "counterfactual_trajectories": counterfactuals,
                "simulator_oracle_reward": oracle_reward,
                "simulator_pseudo_regret": round(
                    oracle_reward - float(selected["independent_evaluation"]["reward"]), 6
                ),
            }
        )

    training_summary = _summarize_cases([row["selected_trajectory"] for row in training_rows])
    learning_curve = []
    for start in range(0, len(training_rows), 20):
        block = training_rows[start : start + 20]
        learning_curve.append(
            {
                "episode_start": start + 1,
                "episode_end": start + len(block),
                "mean_observed_reward": round(
                    mean(float(row["selected_trajectory"]["independent_evaluation"]["reward"]) for row in block),
                    6,
                ),
                "mean_simulator_pseudo_regret": round(
                    mean(float(row["simulator_pseudo_regret"]) for row in block), 6
                ),
            }
        )

    policy.alpha = 0.0  # Frozen evaluation is greedy; no parameter updates occur after this point.
    checkpoint = {
        "study_id": STUDY_ID,
        "algorithm": "DISJOINT_LINUCB_FROZEN_GREEDY",
        "alpha_at_training": EXPLORATION_ALPHA,
        "alpha_at_evaluation": 0.0,
        "ridge": 1.0,
        "actions": list(POLICY_STRATEGIES),
        "feature_names": list(POLICY_FEATURES),
        "parameter_count": len(POLICY_STRATEGIES) * len(POLICY_FEATURES),
        "coefficients_by_action": _policy_weights(policy),
        "sufficient_statistics": policy.summary(),
        "training_episode_count": TRAINING_EPISODES,
        "training_seed_start": TRAIN_SEED_START,
    }
    checkpoint_raw = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    checkpoint["sha256"] = hashlib.sha256(checkpoint_raw.encode("utf-8")).hexdigest()

    empirical = _train_empirical_router(
        [
            {
                "context_bucket": row["context_bucket"],
                "strategy": row["strategy"],
                "independent_evaluation": row["selected_trajectory"]["independent_evaluation"],
            }
            for row in training_rows
        ]
    )
    evaluation_rows: list[dict[str, Any]] = []
    by_policy: dict[str, list[dict[str, Any]]] = {
        "FIXED_DETERMINISTIC": [],
        "FIXED_HYBRID": [],
        "RULE_BASED_ROUTER": [],
        "EMPIRICAL_ROUTER": [],
        "LINUCB_FROZEN_GREEDY": [],
        "SIMULATOR_ORACLE_UPPER_BOUND": [],
    }
    for index in range(EVALUATION_EPISODES):
        episode = generate_episode(
            EVALUATION_SEED_START + index * EVALUATION_SEED_STRIDE,
            f"evaluation-{index + 1:03d}",
        )
        all_trajectories = {strategy: _run_one(episode, strategy) for strategy in POLICY_STRATEGIES}
        context = context_vector(episode["public"])
        learned_action, scores = policy.choose(context)
        rule_action = rule_based_strategy(episode["public"])
        bucket = _episode_bucket(episode["public"])
        empirical_action = empirical["training_context_buckets"].get(
            bucket, empirical["fallback_strategy"]
        )
        oracle_action = max(
            POLICY_STRATEGIES,
            key=lambda strategy: float(all_trajectories[strategy]["independent_evaluation"]["reward"]),
        )
        selected_actions = {
            "FIXED_DETERMINISTIC": "STATIC_DETERMINISTIC",
            "FIXED_HYBRID": "HYBRID_SOLVER",
            "RULE_BASED_ROUTER": rule_action,
            "EMPIRICAL_ROUTER": empirical_action,
            "LINUCB_FROZEN_GREEDY": learned_action,
            "SIMULATOR_ORACLE_UPPER_BOUND": oracle_action,
        }
        selected_trajectories: dict[str, dict[str, Any]] = {}
        for policy_name, selected_action in selected_actions.items():
            selected_trajectories[policy_name] = all_trajectories[selected_action]
            by_policy[policy_name].append(all_trajectories[selected_action])
        evaluation_rows.append(
            {
                "episode_index": index + 1,
                "episode_id": episode["episode_id"],
                "context_vector": context,
                "context_bucket": bucket,
                "frozen_policy_scores": scores,
                "selected_actions": selected_actions,
                "all_strategy_trajectories": all_trajectories,
                "policy_selected_trajectories": selected_trajectories,
            }
        )

    strategy_results = {name: _summarize_cases(rows) for name, rows in by_policy.items()}
    learned_rewards = [
        float(row["independent_evaluation"]["reward"]) for row in by_policy["LINUCB_FROZEN_GREEDY"]
    ]
    fixed_rewards = [
        float(row["independent_evaluation"]["reward"]) for row in by_policy["FIXED_DETERMINISTIC"]
    ]
    result = {
        "study_id": STUDY_ID,
        "protocol_status": "EXECUTED_REGISTERED_CPU_SIMULATION",
        "execution_mode": "CPU_SIMULATED_FRESH_EXECUTION",
        "started_at_utc": started_at,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "protocol_path": PROTOCOL_PATH.as_posix(),
        "protocol_sha256": protocol_sha,
        "train_seed_start": TRAIN_SEED_START,
        "evaluation_seed_start": EVALUATION_SEED_START,
        "training_episodes": TRAINING_EPISODES,
        "evaluation_episodes": EVALUATION_EPISODES,
        "action_registry": list(POLICY_STRATEGIES),
        "feature_names": list(POLICY_FEATURES),
        "reward_definition": {
            "version": "voyagemind-partial-observability-reward-v3",
            "hard_constraint_violation_reward": -1.0,
            "successful_itinerary_base": 0.72,
            "evidence_supported_safe_refusal_base": 0.55,
            "unsupported_or_unsuccessful_result_base": -0.35,
            "preference_weight": 0.13,
            "resource_efficiency_weight": 0.08,
            "tool_utilization_weight": 0.02,
            "reward_bounds": [-1.0, 1.0],
        },
        "policy_checkpoint": checkpoint,
        "policy_checkpoint_sha256": checkpoint["sha256"],
        "training_summary": training_summary,
        "learning_curve_by_20_episodes": learning_curve,
        "actual_exploration": {
            "round_robin_action_coverage_episodes": len(POLICY_STRATEGIES),
            "ucb_selected_below_greedy_mean_count": exploration_count,
            "action_counts": training_summary["action_counts"],
            "actual_policy_updates": TRAINING_EPISODES,
            "test_updates": 0,
        },
        "empirical_router_checkpoint": empirical,
        "evaluation_summary": strategy_results,
        "paired_deltas": {
            "learned_minus_fixed_deterministic_mean_reward": round(
                mean(learned_rewards) - mean(fixed_rewards), 6
            ),
            "learned_minus_fixed_deterministic_task_success_rate": round(
                strategy_results["LINUCB_FROZEN_GREEDY"]["task_success_rate"]
                - strategy_results["FIXED_DETERMINISTIC"]["task_success_rate"],
                6,
            ),
        },
        "model_calls": 0,
        "model_weight_training": "NOT_EXECUTED",
        "llm_weight_training": "NOT_EXECUTED",
        "product_policy_promoted": False,
        "training_trajectories": training_rows,
        "evaluation_trajectories": evaluation_rows,
        "limitations": [
            "Project-authored synthetic roads, route failures and weather; no external travel provider was called.",
            "The strategy policies are executable simulator implementations, not live LLM agents.",
            "Generated evaluation tasks use new seeds and were not used for fitting, but this is not a blind human or independent-lab evaluation.",
            "Simulator oracle rewards use counterfactual runs and are an upper bound, not a deployable policy.",
            "LinUCB updates policy sufficient statistics; no language-model weights were trained or changed.",
        ],
    }
    return result


def _run_one(episode: dict[str, Any], strategy: str) -> dict[str, Any]:
    toolbox = SimulatedToolbox(episode, int(episode["public"]["tool_budget"]))
    execution = execute_strategy(
        episode["public"], strategy, toolbox=toolbox, episode_id=episode["episode_id"]
    )
    evaluation = independently_evaluate(episode, execution)
    return {**execution, "independent_evaluation": evaluation}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run registered CPU policy learning V3.")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--checkpoint-output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output_path = args.output or RESULT_PATH
    checkpoint_path = args.checkpoint_output or CHECKPOINT_PATH
    if not output_path.is_absolute():
        output_path = root / output_path
    if not checkpoint_path.is_absolute():
        checkpoint_path = root / checkpoint_path
    if output_path.resolve() != (root / RESULT_PATH).resolve():
        raise SystemExit("Output must use the single registered result path; study replay is disabled.")
    if checkpoint_path.resolve() != (root / CHECKPOINT_PATH).resolve():
        raise SystemExit("Checkpoint must use the single registered checkpoint path.")
    result = run_study(root)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = result["policy_checkpoint"]
    checkpoint_path.write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "output": str(output_path),
                "checkpoint_output": str(checkpoint_path),
                "source_git_sha": result["source_git_sha"],
                "protocol_sha256": result["protocol_sha256"],
                "training_summary": result["training_summary"],
                "evaluation_summary": result["evaluation_summary"],
                "checkpoint_sha256": result["policy_checkpoint_sha256"],
                "model_calls": 0,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
