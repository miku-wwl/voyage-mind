from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.domain.schemas import TripRequest
from app.evaluation.datasets import dataset_sha256, load_dataset, select_evaluation_scenarios
from app.evaluation.trajectory import build_evaluation_trajectory
from app.learning.contextual_bandit import LinUCB
from app.learning.reward import REWARD_VERSION, compute_reward
from app.planning.optimizer import (
    _canonical_city,
    _confirmed_preferred_cities,
)
from scripts.evaluate_planning_research import (
    candidate_constraint_check,
    execute_scenario,
    has_hard_constraint_violation,
)

STRATEGY_SOLVER = "DETERMINISTIC_OR_TOOLS_BASELINE"
STRATEGY_FIXTURE = "LANGGRAPH_FIXTURE_AGENT"
ACTIONS = (STRATEGY_SOLVER, STRATEGY_FIXTURE)
FEATURE_NAMES = (
    "intercept",
    "trip_duration_scaled",
    "travellers_scaled",
    "must_visit_count_scaled",
    "excluded_place_count_scaled",
    "confirmed_preference_count_scaled",
    "explicit_uncertainty_request",
    "additional_requirements_length_scaled",
    "walking_limit_present",
    "driving_limit_present",
    "date_range_present",
)
UNCERTAINTY_TERMS = (
    "unknown",
    "unverified",
    "not live",
    "not verified",
    "confirm availability",
    "check availability",
    "current schedule",
    "current price",
)


def _clean_source_sha() -> str:
    status = subprocess.run(
        ["git", "status", "--porcelain"], check=True, capture_output=True, text=True
    ).stdout.strip()
    if status:
        raise RuntimeError("Commit source and protocol changes before starting this registered run.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _input_context(scenario: dict[str, Any]) -> tuple[list[float], str]:
    request = scenario["request"]
    start_value = request.get("start_date")
    end_value = request.get("end_date")
    try:
        start = date.fromisoformat(str(start_value)) if start_value else None
        end = date.fromisoformat(str(end_value)) if end_value else None
    except ValueError:
        start = None
        end = None
    if start is not None and end is not None and end >= start:
        date_range_present = True
        duration = max(1, (end - start).days + 1)
    else:
        date_range_present = False
        duration = 0
    goal_text = str(request.get("goal", ""))
    requirement_text = str(request.get("additional_requirements", ""))
    observable_text = f"{goal_text} {requirement_text}".casefold()
    explicit_uncertainty = any(term in observable_text for term in UNCERTAINTY_TERMS)
    must_visit = request.get("must_visit") or []
    excluded = request.get("excluded_places") or []
    preferences = request.get("confirmed_preferences") or []
    complexity = duration + 2 * len(must_visit) + len(excluded) + len(preferences)
    if explicit_uncertainty:
        complexity += 3
    if explicit_uncertainty or not date_range_present:
        bucket = "explicit_information_uncertainty"
    elif complexity >= 10:
        bucket = "higher_observable_complexity"
    else:
        bucket = "lower_observable_complexity"
    context = [
        1.0,
        min(duration, 14) / 14.0 if date_range_present else 0.0,
        min(int(request.get("travellers", 1)), 8) / 8.0,
        min(len(must_visit), 8) / 8.0,
        min(len(excluded), 8) / 8.0,
        min(len(preferences), 8) / 8.0,
        float(explicit_uncertainty),
        min(len(requirement_text), 400) / 400.0,
        float(request.get("max_walking_distance_km") is not None),
        float(request.get("max_daily_driving_minutes") is not None),
        float(date_range_present),
    ]
    return context, bucket


def _rule_based_action(scenario: dict[str, Any]) -> str:
    context, _ = _input_context(scenario)
    if context[6] or context[3] + context[4] >= 0.5 or context[1] >= 0.5:
        return STRATEGY_FIXTURE
    return STRATEGY_SOLVER


def _empirical_router(training: list[dict[str, Any]]) -> Callable[[dict[str, Any]], str]:
    rewards: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    global_rewards: dict[str, list[float]] = defaultdict(list)
    for row in training:
        action = str(row["action"])
        reward = float(row["reward"]["value"])
        rewards[str(row["complexity_bucket"])][action].append(reward)
        global_rewards[action].append(reward)

    def choose(scenario: dict[str, Any]) -> str:
        _, bucket = _input_context(scenario)
        observed = rewards.get(bucket) or global_rewards
        means = {
            action: sum(observed[action]) / len(observed[action])
            for action in observed
            if observed[action]
        }
        if not means:
            return STRATEGY_SOLVER
        return max(ACTIONS, key=lambda action: (means.get(action, -2.0), action == STRATEGY_SOLVER))

    return choose


def _execute_and_score(scenario: dict[str, Any], action: str) -> dict[str, Any]:
    request = TripRequest.model_validate(scenario["request"])
    result = execute_scenario(scenario, action)
    expected_outcomes = set(scenario.get("expected_solver_outcomes", []))
    outcome_correct = result["solver_outcome"] in expected_outcomes

    expected_unknown = set(scenario.get("unverified_constraints", []))
    assessment_map = {item.get("name"): item.get("status") for item in result["assessments"]}
    unknown_preserved = (
        all(assessment_map.get(name) == "UNVERIFIED" for name in expected_unknown)
        if expected_unknown
        else None
    )

    failure_recovery_match: bool | None = None
    injection = scenario.get("failure_injection") or {}
    if injection and action == STRATEGY_FIXTURE:
        matching = [item for item in result["observations"] if item.get("name") == injection.get("tool_name")]
        recovered = any(item.get("status") == "failed" for item in matching) and any(
            item.get("status") == "succeeded" for item in matching
        )
        failure_recovery_match = recovered == scenario.get("expected_tool_recovered")

    replan_success: bool | None = None
    replan_result: dict[str, Any] | None = None
    if scenario.get("replan_request"):
        replan_scenario = {**scenario, "request": scenario["replan_request"], "failure_injection": {}}
        replan_result = execute_scenario(replan_scenario, action)
        closed_place = str((scenario.get("environment_change") or {}).get("place", "")).casefold()
        replan_success = (
            replan_result["solver_outcome"]
            in set(scenario.get("expected_replan_outcomes", expected_outcomes))
            and closed_place not in {str(city).casefold() for city in replan_result["cities"]}
        )

    task_success = outcome_correct and unknown_preserved is not False
    if replan_success is not None:
        task_success = task_success and replan_success
    if failure_recovery_match is not None:
        task_success = task_success and failure_recovery_match

    hard_violation = has_hard_constraint_violation(result)
    checks = {str(item["name"]): bool(item["passed"]) for item in result["checks"]}
    candidate_available = bool(result["cities"])
    preferred_cities = _confirmed_preferred_cities(request)
    preference_satisfaction: bool | None = None
    if preferred_cities:
        selected_cities: set[str] = set()
        for city in result["cities"]:
            try:
                selected_cities.add(_canonical_city(city))
            except ValueError:
                continue
        preference_satisfaction = bool(preferred_cities.intersection(selected_cities))

    metrics = {
        "scorable_offline": scenario.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE",
        "task_success": task_success,
        "hard_constraint_violation": hard_violation,
        "hard_constraint_satisfaction": not hard_violation if candidate_available else None,
        "budget_compliance": candidate_constraint_check(result, checks, "budget_compliance"),
        "time_feasibility": candidate_constraint_check(result, checks, "daily_driving_limit"),
        "route_feasibility": candidate_constraint_check(result, checks, "route_feasibility", "daily_driving_limit"),
        "preference_satisfaction": preference_satisfaction,
        "tool_call_count": int(result["tool_call_count"])
        + (int(replan_result["tool_call_count"]) if replan_result else 0),
        "estimated_cost_usd": None,
        "replanning_success": replan_success,
    }
    reward = compute_reward(
        metrics,
        candidate_available=candidate_available,
        task_requires_candidate=scenario.get("expected_feasible") is True,
        max_tool_calls=8,
        cost_budget_usd=None,
    )
    failure_category = (
        "tool_recovery_mismatch"
        if failure_recovery_match is False
        else "solver_outcome_mismatch"
        if not outcome_correct
        else "unverified_constraint_loss"
        if unknown_preserved is False
        else "replanning_failure"
        if replan_success is False
        else "hard_constraint_violation"
        if hard_violation
        else None
    )
    transition_events = list(result.get("trajectory_events", []))
    if replan_result:
        transition_events.extend(
            {
                **event,
                "phase": f"replan_{event.get('phase', 'execution')}",
            }
            for event in replan_result.get("trajectory_events", [])
        )
    if not transition_events:
        transition_events = [
            {
                "sequence": 1,
                "phase": "solver",
                "status": "completed" if outcome_correct else "outcome_mismatch",
                "solver_outcome": result["solver_outcome"],
            },
            {
                "sequence": 2,
                "phase": "independent_validation",
                "status": "completed" if result["checks"] else "no_candidate",
                "check_count": len(result["checks"]),
                "passed_check_count": sum(bool(item.get("passed")) for item in result["checks"]),
            },
        ]
    combined_observations = [*result["observations"]]
    if replan_result:
        combined_observations.extend(replan_result["observations"])
    combined_tool_calls = metrics["tool_call_count"]
    trajectory = build_evaluation_trajectory(
        scenario=scenario,
        strategy=action,
        configuration={
            "selected_split": scenario.get("split"),
            "source_mode": "SIMULATED_DATA",
            "model_mode": "FIXTURE_MODEL" if action == STRATEGY_FIXTURE else "NOT_USED",
            "model_identifier": "fixture-nz-travel-v1" if action == STRATEGY_FIXTURE else "NOT_USED",
            "prompt_version": "voyagemind-single-agent-v1" if action == STRATEGY_FIXTURE else "NOT_USED",
            "model_call_count": 0,
            "tool_call_count": combined_tool_calls,
            "cost_usd": "0.000000_NO_LIVE_MODEL_CALL",
        },
        state_transitions=transition_events,
        observations=combined_observations,
        candidate_cities=result["cities"],
        validation_results=result["checks"],
        solver_outcome=result["solver_outcome"],
        final_status=result.get(
            "final_status", "completed" if outcome_correct else "failed"
        ),
        task_success=task_success,
        failure_category=failure_category,
        reward=reward,
    )
    if replan_result is not None:
        trajectory["replanning"] = {
            "request": scenario["replan_request"],
            "solver_outcome": replan_result["solver_outcome"],
            "candidate_cities": replan_result["cities"],
            "independent_validation": replan_result["checks"],
            "status": "SUCCESS" if replan_success else "FAILURE",
        }
    return {
        "execution_id": str(uuid4()),
        "scenario_id": scenario["id"],
        "split": scenario["split"],
        "category": scenario["category"],
        "action": action,
        "task_success": task_success,
        "expected_outcome_correct": outcome_correct,
        "hard_constraint_violation": hard_violation,
        "tool_call_count": combined_tool_calls,
        "model_call_count": 0,
        "reward": reward,
        "trajectory": trajectory,
        "execution_status": "EXECUTED_SIMULATED_ENVIRONMENT",
    }


def _select_scenarios(split: str) -> list[dict[str, Any]]:
    dataset = load_dataset("planning-research-v2")
    return [
        row
        for row in select_evaluation_scenarios(dataset, split)
        if row.get("research_status", "SCORABLE_OFFLINE") == "SCORABLE_OFFLINE"
    ]


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 6) if values else None


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rewards = [float(row["reward"]["value"]) for row in rows]
    return {
        "execution_count": len(rows),
        "mean_reward": _mean(rewards),
        "cumulative_reward": round(sum(rewards), 6),
        "task_success_rate": _mean([float(row["task_success"]) for row in rows]),
        "hard_constraint_violations": sum(bool(row["hard_constraint_violation"]) for row in rows),
        "mean_tool_calls": _mean([float(row["tool_call_count"]) for row in rows]),
        "model_calls": sum(int(row["model_call_count"]) for row in rows),
        "selected_action_counts": {
            action: sum(row["action"] == action for row in rows) for action in ACTIONS
        },
    }


def run_experiment(
    seed: int,
    alpha: float,
    *,
    warm_start_per_action: int = 0,
    source_sha: str | None = None,
) -> dict[str, Any]:
    if warm_start_per_action < 0:
        raise ValueError("Warm-start episodes per action cannot be negative.")
    started_at = datetime.now(timezone.utc)
    source_sha = source_sha or _clean_source_sha()
    dataset = load_dataset("planning-research-v2")
    digest = dataset_sha256("planning-research-v2")
    training_cases = _select_scenarios("TRAIN")
    development_cases = _select_scenarios("DEVELOPMENT")
    if not training_cases or not development_cases:
        raise RuntimeError("The frozen training and development splits must both contain scorable tasks.")

    rng = random.Random(seed)
    rng.shuffle(training_cases)
    policy = LinUCB(actions=ACTIONS, dimension=len(FEATURE_NAMES), alpha=alpha)
    training_rows: list[dict[str, Any]] = []
    cumulative_reward = 0.0
    selected_by: dict[str, int] = defaultdict(int)
    exploration_decisions = 0
    warm_start_decisions = 0
    for episode, scenario in enumerate(training_cases, start=1):
        context, bucket = _input_context(scenario)
        warm_start = episode <= len(ACTIONS) * warm_start_per_action
        if warm_start:
            action = ACTIONS[(episode - 1) % len(ACTIONS)]
            scores = policy.scores(context)
        else:
            action, scores = policy.choose(context)
        greedy_action = max(
            scores,
            key=lambda item: (float(item["estimated_reward"]), -ACTIONS.index(str(item["action"]))),
        )["action"]
        exploratory = action != greedy_action
        row = _execute_and_score(scenario, action)
        reward = float(row["reward"]["value"])
        policy.update(action, context, reward)
        selected_by[action] += 1
        exploration_decisions += int(exploratory)
        warm_start_decisions += int(warm_start)
        cumulative_reward += reward
        recent = [float(item["reward"]["value"]) for item in training_rows[-4:]] + [reward]
        row.update(
            {
                "episode": episode,
                "context_features": dict(zip(FEATURE_NAMES, context, strict=True)),
                "complexity_bucket": bucket,
                "linucb_scores_before_update": scores,
                "selected_by_warm_start": warm_start,
                "selected_by_exploration_bonus": exploratory and not warm_start,
                "cumulative_reward": round(cumulative_reward, 6),
                "moving_mean_reward_5": _mean(recent),
            }
        )
        training_rows.append(row)

    def learned_action(scenario: dict[str, Any]) -> str:
        context, _ = _input_context(scenario)
        scores = policy.scores(context)
        chosen = max(
            scores,
            key=lambda item: (float(item["estimated_reward"]), -ACTIONS.index(str(item["action"]))),
        )
        return str(chosen["action"])

    empirical_action = _empirical_router(training_rows)
    routers: dict[str, Callable[[dict[str, Any]], str]] = {
        "FIXED_DETERMINISTIC": lambda _scenario: STRATEGY_SOLVER,
        "RULE_BASED_TWO_ACTION": _rule_based_action,
        "EMPIRICAL_CONTEXT_BUCKET": empirical_action,
        "LINUCB_FROZEN_GREEDY": learned_action,
    }
    heldout_runs: dict[str, list[dict[str, Any]]] = {}
    for policy_name, choose in routers.items():
        runs: list[dict[str, Any]] = []
        for scenario in development_cases:
            context, bucket = _input_context(scenario)
            row = _execute_and_score(scenario, choose(scenario))
            row.update(
                {
                    "policy_name": policy_name,
                    "context_features": dict(zip(FEATURE_NAMES, context, strict=True)),
                    "complexity_bucket": bucket,
                }
            )
            runs.append(row)
        heldout_runs[policy_name] = runs

    oracle_runs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for scenario in development_cases:
        for action in ACTIONS:
            row = _execute_and_score(scenario, action)
            row["policy_name"] = "TWO_ACTION_SIMULATOR_ORACLE"
            oracle_runs[str(scenario["id"])].append(row)
    oracle_reward: dict[str, float] = {}
    oracle_action: dict[str, str] = {}
    oracle_details: list[dict[str, Any]] = []
    for scenario_id, rows in sorted(oracle_runs.items()):
        winner = max(
            rows,
            key=lambda row: (float(row["reward"]["value"]), row["action"] == STRATEGY_SOLVER),
        )
        oracle_reward[scenario_id] = float(winner["reward"]["value"])
        oracle_action[scenario_id] = str(winner["action"])
        oracle_details.extend(rows)

    comparison: dict[str, Any] = {}
    regret_rows: list[dict[str, Any]] = []
    for policy_name, rows in heldout_runs.items():
        summary = _summarize(rows)
        regrets = []
        for row in rows:
            regret = oracle_reward[str(row["scenario_id"])] - float(row["reward"]["value"])
            regrets.append(regret)
            regret_rows.append(
                {
                    "policy_name": policy_name,
                    "scenario_id": row["scenario_id"],
                    "chosen_action": row["action"],
                    "chosen_reward": row["reward"]["value"],
                    "simulator_oracle_action": oracle_action[str(row["scenario_id"])],
                    "simulator_oracle_reward": oracle_reward[str(row["scenario_id"])],
                    "pseudo_regret": round(regret, 6),
                }
            )
        summary["mean_simulator_pseudo_regret"] = _mean(regrets)
        summary["cumulative_simulator_pseudo_regret"] = round(sum(regrets), 6)
        comparison[policy_name] = summary

    return {
        "study_id": (
            "voyagemind-cpu-contextual-bandit-pilot-v2"
            if warm_start_per_action
            else "voyagemind-cpu-contextual-bandit-pilot-v1"
        ),
        "protocol_status": "EXECUTED_OFFLINE_SIMULATION",
        "execution_mode": "CPU_ONLY_FRESH_SIMULATED_EXECUTION",
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_git_sha": source_sha,
        "dataset_version": "planning-research-v2",
        "dataset_sha256": digest,
        "dataset_license": dataset["license"],
        "training_split": "TRAIN",
        "evaluation_split": "DEVELOPMENT_PUBLIC_NOT_BLIND",
        "train_scenarios_previously_visible": True,
        "development_scenarios_used_to_fit_policy": False,
        "policy_algorithm": policy.summary(),
        "policy_parameters": {
            "alpha": alpha,
            "ridge": 1.0,
            "seed": seed,
            "warm_start_per_action": warm_start_per_action,
            "warm_start_schedule": (
                "ROUND_ROBIN_FIRST_EPISODES" if warm_start_per_action else "NONE"
            ),
        },
        "feature_names": list(FEATURE_NAMES),
        "action_space": {
            "available_offline_actions": list(ACTIONS),
            "live_model_actions": "BLOCKED_BY_GATE_A_NO_GO",
            "unsupported_actions": ["DIRECT_LLM", "REACT_LIVE", "PLAN_AND_EXECUTE_LIVE", "HYBRID_LIVE", "MULTI_AGENT_LIVE"],
        },
        "reward_version": REWARD_VERSION,
        "reward_source": "actual per-run VoyageMind fixture/OR-Tools execution and independent constraint checks; no hand-assigned reward",
        "learning_curve": training_rows,
        "training_summary": {
            **_summarize(training_rows),
            "exploration_decisions": exploration_decisions,
            "exploration_rate": round(exploration_decisions / len(training_rows), 6),
            "warm_start_decisions": warm_start_decisions,
            "warm_start_action_counts": {
                action: sum(
                    row["action"] == action and row["selected_by_warm_start"]
                    for row in training_rows
                )
                for action in ACTIONS
            },
            "context_order_sha256": hashlib.sha256(
                "\n".join(str(row["scenario_id"]) for row in training_rows).encode("utf-8")
            ).hexdigest(),
        },
        "development_policy_comparison": comparison,
        "development_policy_executions": heldout_runs,
        "simulator_oracle_executions": oracle_details,
        "simulator_pseudo_regret_by_case": regret_rows,
        "model_calls": 0,
        "input_tokens": "NOT_APPLICABLE_NO_MODEL_CALL",
        "output_tokens": "NOT_APPLICABLE_NO_MODEL_CALL",
        "model_cost_usd": "0.000000",
        "aws_cost_usd": "0.000000",
        "deepseek_api_calls": 0,
        "limitations": [
            "This is a synthetic simulator pilot, not live LLM policy learning.",
            "The action set contains only two already implemented offline paths; model-backed strategies are unavailable after Gate A NO_GO.",
            "TRAIN scenarios and historical outcomes are public; the policy used fresh executions, not historical reward replay, but task novelty is limited.",
            "DEVELOPMENT is a public fixed split, not a blind or independently authored challenge set.",
            "The two-action simulator oracle is a task-wise upper bound from separately executed actions, not an attainable deployable router.",
            "One seed, one small task split, deterministic fixture observations, and no significance analysis limit generalization.",
            "No real travel provider, external model API, Agent Lightning runtime, or model-weight update was used.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run fresh CPU-only contextual policy learning in VoyageMind's simulated environment.")
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument("--alpha", type=float, default=0.6)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = run_experiment(seed=args.seed, alpha=args.alpha)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "output": str(output.resolve()),
        "source_git_sha": result["source_git_sha"],
        "training": result["training_summary"],
        "development": result["development_policy_comparison"],
        "model_calls": 0,
        "elapsed_seconds": round(
            (datetime.fromisoformat(result["finished_at_utc"]) - datetime.fromisoformat(result["started_at_utc"])).total_seconds(),
            3,
        ),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
