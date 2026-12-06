from __future__ import annotations

from typing import Any

HANDOFF_SCHEMA = "voyagemind.agent-lightning-rollout-handoff.v1"


def build_agent_lightning_handoff(
    *,
    run_id: str,
    dataset_version: str,
    dataset_sha256: str,
    source_git_sha: str,
    strategy: str,
    scenario_id: str,
    metrics: dict[str, Any],
) -> dict[str, Any]:
    """Create a privacy-minimized handoff record, not a native trainer payload."""
    if str(metrics.get("split", "")).upper() != "TRAIN":
        raise ValueError("Agent Lightning handoff exports are restricted to TRAIN records.")
    if not metrics.get("scorable_offline", False):
        raise ValueError("NOT_TESTED scenarios cannot be exported as learning rollouts.")
    trajectory = metrics.get("trajectory") or {}
    events: list[dict[str, Any]] = []
    for item in trajectory.get("state_transitions", []):
        if isinstance(item, dict):
            events.append(
                {
                    "type": "voyagemind.transition",
                    "sequence": item.get("sequence"),
                    "phase": item.get("phase"),
                    "node": item.get("node"),
                    "role": item.get("role"),
                    "status": item.get("status"),
                }
            )
    for item in trajectory.get("tool_calls", []):
        if isinstance(item, dict):
            events.append(
                {
                    "type": "voyagemind.tool_call",
                    "tool": item.get("tool"),
                    "status": item.get("status"),
                    "duration_ms": item.get("duration_ms"),
                }
            )
    reward = metrics.get("reward") or {}
    events.append(
        {
            "type": "reward",
            "value": reward.get("value"),
            "version": reward.get("version"),
            "hard_gate": reward.get("hard_gate"),
        }
    )
    model_calls = int(metrics.get("model_call_count", 0) or 0)
    return {
        "schema": HANDOFF_SCHEMA,
        "rollout_id": f"{run_id}:{scenario_id}",
        "dataset": {
            "version": dataset_version,
            "sha256": dataset_sha256,
            "split": "TRAIN",
            "scenario_id": scenario_id,
            "category": metrics.get("category"),
            "data_mode": metrics.get("data_mode", "SIMULATED_DATA"),
        },
        "agent": {"strategy": strategy, "source_git_sha": source_git_sha},
        "outcome": {
            "task_success": metrics.get("task_success"),
            "failure_category": metrics.get("failure_category"),
        },
        "events": events,
        "training_eligible": False,
        "training_exclusion_reasons": [
            reason
            for reason, applies in (
                ("NO_MODEL_REQUEST_EVENTS", model_calls <= 0),
                ("TOKEN_IDS_AND_LOG_PROBABILITIES_NOT_CAPTURED", True),
                ("SYNTHETIC_FIXTURE_TRAJECTORY", metrics.get("data_mode") == "SIMULATED_DATA"),
            )
            if applies
        ],
        "native_agent_lightning_payload": False,
    }
