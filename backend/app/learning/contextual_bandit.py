from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence


@dataclass
class _ArmState:
    matrix: list[list[float]]
    reward_vector: list[float]
    observation_count: int = 0
    reward_total: float = 0.0


@dataclass
class LinUCB:
    """Small, dependency-free disjoint LinUCB policy for bounded CPU experiments."""

    actions: tuple[str, ...]
    dimension: int
    alpha: float = 0.6
    ridge: float = 1.0
    _arms: dict[str, _ArmState] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not self.actions or len(set(self.actions)) != len(self.actions):
            raise ValueError("Actions must be a non-empty tuple of unique names.")
        if self.dimension < 1:
            raise ValueError("Context dimension must be positive.")
        if not math.isfinite(self.alpha) or self.alpha < 0:
            raise ValueError("alpha must be finite and non-negative.")
        if not math.isfinite(self.ridge) or self.ridge <= 0:
            raise ValueError("ridge must be finite and positive.")
        self._arms = {
            action: _ArmState(
                matrix=[
                    [self.ridge if row == column else 0.0 for column in range(self.dimension)]
                    for row in range(self.dimension)
                ],
                reward_vector=[0.0] * self.dimension,
            )
            for action in self.actions
        }

    def scores(self, context: Sequence[float]) -> list[dict[str, float | str]]:
        vector = self._context(context)
        scores: list[dict[str, float | str]] = []
        for action in self.actions:
            state = self._arms[action]
            weights = _solve(state.matrix, state.reward_vector)
            inverse_context = _solve(state.matrix, vector)
            mean = _dot(vector, weights)
            confidence = math.sqrt(max(0.0, _dot(vector, inverse_context)))
            scores.append(
                {
                    "action": action,
                    "estimated_reward": mean,
                    "exploration_bonus": self.alpha * confidence,
                    "upper_confidence_bound": mean + self.alpha * confidence,
                }
            )
        return scores

    def choose(self, context: Sequence[float]) -> tuple[str, list[dict[str, float | str]]]:
        scored = self.scores(context)
        chosen = max(
            scored,
            key=lambda item: (
                float(item["upper_confidence_bound"]),
                -self.actions.index(str(item["action"])),
            ),
        )
        return str(chosen["action"]), scored

    def update(self, action: str, context: Sequence[float], reward: float) -> None:
        if action not in self._arms:
            raise ValueError(f"Unknown action: {action}")
        if not math.isfinite(reward) or not -1.0 <= reward <= 1.0:
            raise ValueError("Reward must be finite and within [-1, 1].")
        vector = self._context(context)
        state = self._arms[action]
        for row in range(self.dimension):
            state.reward_vector[row] += reward * vector[row]
            for column in range(self.dimension):
                state.matrix[row][column] += vector[row] * vector[column]
        state.observation_count += 1
        state.reward_total += reward

    def summary(self) -> dict[str, object]:
        return {
            "algorithm": "DISJOINT_LINUCB",
            "actions": list(self.actions),
            "dimension": self.dimension,
            "alpha": self.alpha,
            "ridge": self.ridge,
            "arms": {
                action: {
                    "observation_count": state.observation_count,
                    "mean_observed_reward": (
                        state.reward_total / state.observation_count if state.observation_count else None
                    ),
                    "reward_vector": list(state.reward_vector),
                    "design_matrix": [list(row) for row in state.matrix],
                }
                for action, state in self._arms.items()
            },
        }

    def _context(self, context: Sequence[float]) -> list[float]:
        if len(context) != self.dimension:
            raise ValueError(f"Expected {self.dimension} context values, received {len(context)}.")
        values = [float(value) for value in context]
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Context values must all be finite.")
        return values


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _solve(matrix: list[list[float]], vector: Sequence[float]) -> list[float]:
    """Solve a small positive-definite linear system by pivoted Gauss-Jordan elimination."""
    size = len(vector)
    augmented = [list(matrix[row]) + [float(vector[row])] for row in range(size)]
    for pivot_column in range(size):
        pivot_row = max(range(pivot_column, size), key=lambda row: abs(augmented[row][pivot_column]))
        pivot = augmented[pivot_row][pivot_column]
        if abs(pivot) < 1e-12:
            raise ValueError("LinUCB design matrix is singular.")
        augmented[pivot_column], augmented[pivot_row] = augmented[pivot_row], augmented[pivot_column]
        scale = augmented[pivot_column][pivot_column]
        augmented[pivot_column] = [value / scale for value in augmented[pivot_column]]
        for row in range(size):
            if row == pivot_column:
                continue
            factor = augmented[row][pivot_column]
            augmented[row] = [
                value - factor * pivot_value
                for value, pivot_value in zip(augmented[row], augmented[pivot_column], strict=True)
            ]
    return [augmented[row][-1] for row in range(size)]
