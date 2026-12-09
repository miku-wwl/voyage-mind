"""Labs I-K: a small contextual bandit, gradient model, and neural policy."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

SEED = 1609
ACTION_NAMES = ["direct", "constraint_solver", "route_aware_solver", "ask_clarification"]


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def array_hash(arrays: dict[str, np.ndarray]) -> str:
    digest = hashlib.sha256()
    for name in sorted(arrays):
        array = np.ascontiguousarray(arrays[name])
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(str(array.dtype).encode("ascii") + b"\0")
        digest.update(np.asarray(array.shape, dtype=np.int64).tobytes())
        digest.update(array.tobytes())
    return digest.hexdigest()


def make_split(count: int, seed: int, prefix: str) -> list[dict[str, Any]]:
    rng = np.random.default_rng(seed)
    rows = []
    for index in range(count):
        features = [
            round(float(rng.uniform(0, 1)), 6),
            round(float(rng.uniform(0, 1)), 6),
            int(rng.integers(0, 2)),
            int(rng.integers(0, 2)),
            int(rng.integers(0, 2)),
            int(rng.integers(0, 2)),
        ]
        state = {"task_id": f"{prefix}-{index:03d}", "features": features}
        state["scenario_hash"] = hashlib.sha256(canonical_json(features)).hexdigest()
        rows.append(state)
    return rows


def features(task: dict[str, Any]) -> np.ndarray:
    return np.asarray(task["features"], dtype=np.float64)


def execute(task: dict[str, Any], action: int) -> dict[str, Any]:
    budget_tight, drive_tight, missing, excluded, _route_sensitive, infeasible = task["features"]
    hard = False
    success = False
    correct_infeasible = False
    unknown_preserved = False
    cost = [0.03, 0.08, 0.12, 0.02][action]
    tool_calls = [1, 2, 3, 0][action]
    if action == 0:  # direct
        hard = bool(infeasible or excluded or budget_tight > 0.75 or drive_tight > 0.85)
        success = not hard and not missing
    elif action == 1 or action == 2:  # constraint solver
        if infeasible:
            correct_infeasible = True
        elif missing:
            unknown_preserved = True
        else:
            success = True
    elif action == 3:  # ask
        unknown_preserved = bool(missing)
    else:
        raise ValueError("action_out_of_range")
    reward = (0.62 * float(success) + 0.20 * float(correct_infeasible)
              + 0.18 * float(unknown_preserved) - 0.12 * cost - 0.015 * tool_calls)
    if hard:
        reward = -1.0 - 0.1 * int(bool(excluded) + bool(infeasible))
    return {"success": success, "hard_violation": hard, "correct_infeasible": correct_infeasible,
            "unknown_preserved": unknown_preserved, "cost": cost, "tool_calls": tool_calls,
            "reward": reward}


def rule_action(task: dict[str, Any]) -> int:
    budget, drive, missing, excluded, route_sensitive, infeasible = task["features"]
    if missing:
        return 3
    if infeasible:
        return 1
    if drive > 0.60 or route_sensitive:
        return 2
    if budget > 0.60 or excluded:
        return 1
    return 0


def summarize_policy(tasks: list[dict[str, Any]], choose) -> dict[str, Any]:
    outcomes = [execute(task, int(choose(task))) for task in tasks]
    n = len(outcomes)
    return {
        "task_count": n,
        "mean_reward": round(float(np.mean([row["reward"] for row in outcomes])), 6),
        "success_rate": round(sum(row["success"] for row in outcomes) / n, 6),
        "hard_violation_rate": round(sum(row["hard_violation"] for row in outcomes) / n, 6),
        "correct_infeasible_rate": round(sum(row["correct_infeasible"] for row in outcomes) / n, 6),
        "unknown_preservation_rate": round(sum(row["unknown_preserved"] for row in outcomes) / n, 6),
        "mean_cost": round(float(np.mean([row["cost"] for row in outcomes])), 6),
        "mean_tool_calls": round(float(np.mean([row["tool_calls"] for row in outcomes])), 6),
    }


class LinUCB:
    def __init__(self, action_count: int, feature_count: int, alpha: float = 0.45) -> None:
        self.alpha = alpha
        self.A = [np.eye(feature_count, dtype=np.float64) for _ in range(action_count)]
        self.b = [np.zeros(feature_count, dtype=np.float64) for _ in range(action_count)]
        self.updates = 0

    def choose(self, x: np.ndarray) -> int:
        scores = []
        for A, b in zip(self.A, self.b):
            theta = np.linalg.solve(A, b)
            bonus = self.alpha * np.sqrt(max(float(x @ np.linalg.solve(A, x)), 0.0))
            scores.append(float(theta @ x + bonus))
        return int(np.argmax(scores))

    def update(self, x: np.ndarray, action: int, reward: float) -> None:
        self.A[action] += np.outer(x, x)
        self.b[action] += x * reward
        self.updates += 1

    def state(self) -> dict[str, np.ndarray]:
        return {f"A_{i}": value for i, value in enumerate(self.A)} | {
            f"b_{i}": value for i, value in enumerate(self.b)}


def run_linucb(train: list[dict[str, Any]], test: list[dict[str, Any]]) -> tuple[LinUCB, dict[str, Any]]:
    model = LinUCB(len(ACTION_NAMES), len(train[0]["features"]) + 1)
    initial_hash = array_hash(model.state())
    before_test = summarize_policy(test, lambda task: model.choose(np.append(features(task), 1.0)))
    for task in train:
        x = np.append(features(task), 1.0)
        action = model.choose(x)
        model.update(x, action, execute(task, action)["reward"])
    report = summarize_policy(test, lambda task: model.choose(np.append(features(task), 1.0)))
    report.update({"optimizer_updates": model.updates,
                   "before_training_test_reward": before_test["mean_reward"],
                   "initial_parameter_hash": initial_hash,
                   "parameter_state_hash": array_hash(model.state()),
                   "parameters_changed": initial_hash != array_hash(model.state()),
                   "training_protocol": "disjoint-arm LinUCB; only selected arm reward is observed per train task"})
    return model, report


def sigmoid_train() -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    rng = np.random.default_rng(SEED + 1)
    x = rng.normal(size=(256, 4)).astype(np.float64)
    teacher = np.asarray([0.7, -0.6, 0.45, 0.3])
    y = (x @ teacher + 0.15 * np.sin(x[:, 0]) > 0).astype(np.float64).reshape(-1, 1)
    order = rng.permutation(len(x))
    train_ids, test_ids = order[:200], order[200:]
    xt = np.column_stack([x[train_ids], np.ones(len(train_ids))])
    xv = np.column_stack([x[test_ids], np.ones(len(test_ids))])
    yt, yv = y[train_ids], y[test_ids]
    w = np.zeros((5, 1), dtype=np.float64)
    initial = {"w": w.copy()}

    def loss(xx: np.ndarray, yy: np.ndarray, ww: np.ndarray) -> float:
        z = np.clip(xx @ ww, -30, 30)
        return float(np.mean(np.logaddexp(0, z) - yy * z))

    initial_loss = loss(xt, yt, w)
    initial_test_loss = loss(xv, yv, w)
    initial_test_accuracy = float(np.mean((xv @ w >= 0).astype(np.float64) == yv))
    for _ in range(300):
        probability = 1 / (1 + np.exp(-np.clip(xt @ w, -30, 30)))
        gradient = xt.T @ (probability - yt) / len(xt)
        w -= 0.18 * gradient
    final = {"w": w.copy()}
    predictions = (xv @ w >= 0).astype(np.float64)
    return ({"parameter_count": int(w.size), "steps": 300,
             "initial_weight_hash": array_hash(initial), "final_weight_hash": array_hash(final),
             "weight_changed": array_hash(initial) != array_hash(final),
             "train_loss_before": round(initial_loss, 6),
             "train_loss_after": round(loss(xt, yt, w), 6),
             "test_loss_before": round(initial_test_loss, 6),
             "test_loss_after": round(loss(xv, yv, w), 6),
             "test_accuracy_before": round(initial_test_accuracy, 6),
             "test_accuracy": round(float(np.mean(predictions == yv)), 6),
             "dataset_split": "seeded 200 train / 56 test"}, final)


def train_neural_policy(train: list[dict[str, Any]], dev: list[dict[str, Any]], test: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    rng = np.random.default_rng(SEED + 2)
    x_train = np.asarray([task["features"] for task in train], dtype=np.float64)
    # The synthetic environment supplies rewards for training tasks only; labels are not exposed for dev/test.
    y_train = np.asarray([int(np.argmax([execute(task, action)["reward"] for action in range(4)])) for task in train])
    width = 12
    params = {
        "W1": rng.normal(0, 0.18, (x_train.shape[1], width)),
        "b1": np.zeros(width, dtype=np.float64),
        "W2": rng.normal(0, 0.18, (width, len(ACTION_NAMES))),
        "b2": np.zeros(len(ACTION_NAMES), dtype=np.float64),
    }
    initial_hash = array_hash(params)

    def choose_with(candidate_params: dict[str, np.ndarray], task: dict[str, Any]) -> int:
        x = features(task)
        logits = np.maximum(x @ candidate_params["W1"] + candidate_params["b1"], 0) @ candidate_params["W2"] + candidate_params["b2"]
        return int(np.argmax(logits))

    before_test = summarize_policy(test, lambda task: choose_with(params, task))
    steps = 0
    batch_size = 24
    epochs = 50
    for _epoch in range(epochs):
        order = rng.permutation(len(x_train))
        for start in range(0, len(order), batch_size):
            ids = order[start:start + batch_size]
            xb, yb = x_train[ids], y_train[ids]
            z1 = xb @ params["W1"] + params["b1"]
            h = np.maximum(z1, 0)
            logits = h @ params["W2"] + params["b2"]
            logits -= logits.max(axis=1, keepdims=True)
            probs = np.exp(logits)
            probs /= probs.sum(axis=1, keepdims=True)
            probs[np.arange(len(ids)), yb] -= 1
            probs /= len(ids)
            gW2 = h.T @ probs
            gb2 = probs.sum(axis=0)
            dh = probs @ params["W2"].T
            dz1 = dh * (z1 > 0)
            gW1 = xb.T @ dz1
            gb1 = dz1.sum(axis=0)
            # Fixed learning rate, no test-driven adjustment.
            lr = 0.08
            params["W1"] -= lr * gW1
            params["b1"] -= lr * gb1
            params["W2"] -= lr * gW2
            params["b2"] -= lr * gb2
            steps += 1

    def choose(task: dict[str, Any]) -> int:
        return choose_with(params, task)

    final_hash = array_hash(params)
    report = summarize_policy(test, choose)
    report.update({"parameter_count": int(sum(array.size for array in params.values())),
                   "trainable_parameters": int(sum(array.size for array in params.values())),
                   "optimizer_steps": steps, "epochs": epochs, "batch_size": batch_size,
                   "before_training_test_reward": before_test["mean_reward"],
                   "initial_weight_hash": initial_hash, "final_weight_hash": final_hash,
                   "weights_changed": initial_hash != final_hash,
                   "train_best_action_accuracy": round(float(np.mean([
                       choose(task) == y_train[index] for index, task in enumerate(train)])), 6),
                   "dev_reward": summarize_policy(dev, choose)["mean_reward"],
                   "learning_type": "supervised policy distillation from synthetic train-split reward oracle; not LLM training"})
    return report, params


def run_policy_experiments(output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    train = make_split(180, SEED + 10, "train")
    dev = make_split(60, SEED + 11, "dev")
    test = make_split(80, SEED + 12, "test")
    split_hashes = {name: content_hash(rows) for name, rows in {"train": train, "development": dev, "sealed_evaluation": test}.items()}
    hash_sets = [{row["scenario_hash"] for row in rows} for rows in (train, dev, test)]
    if any(hash_sets[i] & hash_sets[j] for i in range(3) for j in range(i + 1, 3)):
        raise AssertionError("scenario split overlap")
    dataset = {"schema_version": 1, "synthetic": True,
               "notice": "Scenario features are generated locally; no model/API or private data is used.",
               "splits": {"train": train, "development": dev, "sealed_evaluation": test},
               "split_hashes": split_hashes}
    (output_dir.parent / "data").mkdir(parents=True, exist_ok=True)
    (output_dir.parent / "data" / "policy_splits.json").write_bytes(canonical_json(dataset) + b"\n")
    linucb, lin_report = run_linucb(train, test)
    mlp_report, mlp_params = train_neural_policy(train, dev, test)
    logit_report, logit_params = sigmoid_train()
    np.savez_compressed(output_dir / "linucb_state.npz", **linucb.state())
    np.savez_compressed(output_dir / "logistic_regression.npz", **logit_params)
    np.savez_compressed(output_dir / "neural_policy.npz", **mlp_params)
    reports = {
        "seed": SEED,
        "dataset": {"synthetic": True, "counts": {"train": len(train), "development": len(dev), "sealed_evaluation": len(test)},
                    "split_hashes": split_hashes, "overlap_count": 0},
        "lab_i_linucb": lin_report,
        "lab_j_gradient_descent": logit_report,
        "lab_k_policy_comparison": {
            "action_names": ACTION_NAMES,
            "fixed_solver": summarize_policy(test, lambda _task: 1),
            "rule_based": summarize_policy(test, rule_action),
            "linucb": summarize_policy(test, lambda task: linucb.choose(np.append(features(task), 1.0))),
            "neural_policy": mlp_report,
        },
        "checkpoint_files": {
            name: hashlib.sha256((output_dir / name).read_bytes()).hexdigest()
            for name in ("linucb_state.npz", "logistic_regression.npz", "neural_policy.npz")
        },
        "scope": "small CPU synthetic policy and scalar-model studies; no production model or LLM weights changed",
    }
    (output_dir / "POLICY_TRAINING_RESULTS.json").write_bytes(canonical_json(reports) + b"\n")
    return reports
