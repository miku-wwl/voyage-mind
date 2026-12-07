from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from app.evaluation.datasets import dataset_sha256
from scripts.run_cpu_policy_learning import _clean_source_sha, run_experiment

STUDY_ID = "voyagemind-cpu-contextual-bandit-pilot-v2"
DATASET_VERSION = "planning-research-v2"
DEFAULT_SEEDS = (20261207, 20261208, 20261209)
POLICY_NAMES = (
    "FIXED_DETERMINISTIC",
    "RULE_BASED_TWO_ACTION",
    "EMPIRICAL_CONTEXT_BUCKET",
    "LINUCB_FROZEN_GREEDY",
)


def run_replicates(seeds: tuple[int, ...], alpha: float) -> dict[str, Any]:
    if not seeds or len(seeds) != len(set(seeds)):
        raise ValueError("At least one unique deterministic seed is required.")
    source_sha = _clean_source_sha()
    digest = dataset_sha256(DATASET_VERSION)
    started = datetime.now(timezone.utc)
    runs = [
        run_experiment(
            seed=seed,
            alpha=alpha,
            warm_start_per_action=1,
            source_sha=source_sha,
        )
        for seed in seeds
    ]
    aggregates = {
        policy: {
            "replicate_count": len(runs),
            "mean_reward_across_seeds": round(
                mean(
                    float(run["development_policy_comparison"][policy]["mean_reward"])
                    for run in runs
                ),
                6,
            ),
            "mean_task_success_rate_across_seeds": round(
                mean(
                    float(run["development_policy_comparison"][policy]["task_success_rate"])
                    for run in runs
                ),
                6,
            ),
            "mean_simulator_pseudo_regret_across_seeds": round(
                mean(
                    float(
                        run["development_policy_comparison"][policy][
                            "mean_simulator_pseudo_regret"
                        ]
                    )
                    for run in runs
                ),
                6,
            ),
            "selected_action_counts_across_seeds": {
                action: sum(
                    int(run["development_policy_comparison"][policy]["selected_action_counts"][action])
                    for run in runs
                )
                for action in runs[0]["development_policy_comparison"][policy][
                    "selected_action_counts"
                ]
            },
        }
        for policy in POLICY_NAMES
    }
    return {
        "study_id": STUDY_ID,
        "protocol_status": "EXECUTED_OFFLINE_SIMULATION",
        "execution_mode": "CPU_ONLY_FRESH_SIMULATED_EXECUTION",
        "registered_protocol": (
            "research/results/v1.1.0/closure-2026-12-07/"
            "CPU_POLICY_LEARNING_V2_PROTOCOL.json"
        ),
        "started_at_utc": started.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "dataset_version": DATASET_VERSION,
        "dataset_sha256": digest,
        "training_split": "TRAIN_PUBLIC",
        "evaluation_split": "DEVELOPMENT_PUBLIC_NOT_BLIND",
        "held_out_test_scenarios_loaded": False,
        "replication_seeds": list(seeds),
        "warm_start": {
            "schedule": "ROUND_ROBIN_FIRST_EPISODE_PER_ACTION",
            "episodes_per_action": 1,
            "purpose": "Ensure both registered CPU actions receive fresh outcomes before LinUCB selection.",
        },
        "policy_aggregates": aggregates,
        "replicates": runs,
        "total_model_calls": 0,
        "estimated_model_cost_usd": "0.000000",
        "actual_llm_weight_training": "NOT_EXECUTED",
        "product_policy_promoted": False,
        "limitations": [
            "The task dataset and public development split were previously visible.",
            "This evaluates two offline actions: the deterministic OR-Tools baseline and the fixture LangGraph agent.",
            "The learned router is not a live LLM policy and is not promoted into product runtime.",
            "Development comparisons are descriptive; the simulator oracle is not a deployable policy.",
            "No held-out split, live travel API, paid model API, GPU, or model-weight update was used.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run preregistered, deterministic CPU policy-learning replications."
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--alpha", type=float, default=0.6)
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=list(DEFAULT_SEEDS),
    )
    args = parser.parse_args()
    result = run_replicates(tuple(args.seeds), args.alpha)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        json.dumps(
            {
                "output": str(args.output),
                "source_git_sha": result["source_git_sha"],
                "replication_count": len(result["replicates"]),
                "training_summaries": [run["training_summary"] for run in result["replicates"]],
                "policy_aggregates": result["policy_aggregates"],
                "model_calls": 0,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
