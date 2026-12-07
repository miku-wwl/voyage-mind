from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

PROBE_NAME = "voyagemind-agent-lightning-native-cpu-rollout-v1"
AGL_VERSION = "1.0.3"
REWARD_VERSION = "voyagemind-reward-v1"
TASK: dict[str, Any] = {
    "goal": "Plan a short scenic self-drive trip centered on Queenstown.",
    "origin": "Queenstown",
    "destination": "Queenstown",
    "start_date": "2027-02-10",
    "end_date": "2027-02-12",
    "travellers": 2,
    "currency": "NZD",
    "budget_total_minor": 200_000,
    "transportation": "driving",
    "max_daily_driving_minutes": 240,
    "must_visit": [],
    "excluded_places": [],
    "additional_requirements": "",
    "confirmed_preferences": [],
    "inferred_assumptions": [],
}


def _source_sha() -> str:
    status = subprocess.run(
        [
            "git",
            "-c",
            "core.autocrlf=true",
            "status",
            "--porcelain",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if status:
        raise RuntimeError("Commit the probe protocol and source before executing the rollout.")
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


class VoyageMindNativeProbeAgent:
    """AGL local-runner agent that executes one real VoyageMind CPU planning path."""

    def run(self) -> None:
        from app.domain.schemas import TripRequest
        from app.learning.reward import compute_reward
        from app.planning.optimizer import (
            SolverConfiguration,
            optimize_itinerary,
            validate_itinerary,
        )

        payload = json.loads(os.environ["VOYAGEMIND_AGL_INPUT"])
        request = TripRequest.model_validate(payload["request"])
        event_url = os.environ["AGL_EVENT_URL"]
        event_headers = {"Authorization": f"Bearer {os.environ['AGL_KEY']}"}

        def emit(client: httpx.Client, event_type: str, data: dict[str, Any]) -> None:
            response = client.post(
                event_url,
                headers=event_headers,
                json={"event_type": event_type, "data": data},
            )
            response.raise_for_status()

        with httpx.Client(timeout=10.0) as client:
            emit(
                client,
                "voyagemind_task_started",
                {
                    "probe": PROBE_NAME,
                    "model": "NOT_USED",
                    "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                    "source_sha": payload["source_sha"],
                    "dataset_split": "AGL_NATIVE_CPU_SMOKE",
                    "prompt_version": "NOT_USED",
                },
            )
            emit(
                client,
                "tool_call",
                {
                    "tool_name": "voyagemind.optimize_itinerary",
                    "arguments": {
                        "destination": request.destination,
                        "start_date": request.start_date.isoformat()
                        if request.start_date
                        else None,
                        "end_date": request.end_date.isoformat() if request.end_date else None,
                        "transportation": request.transportation,
                    },
                },
            )

            started = time.perf_counter()
            itinerary = optimize_itinerary(
                request,
                solver_configuration=SolverConfiguration(
                    time_limit_seconds=1.0,
                    workers=1,
                    random_seed=20261207,
                ),
            )
            elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

            # Run the repository's independent checker again after the solver.
            checks = validate_itinerary(
                request,
                itinerary.days,
                itinerary.total_budget_minor,
            )
            check_map = {item.name: item.passed for item in checks}
            hard_constraints_passed = all(item.passed for item in checks)
            task_success = (
                itinerary.solver_outcome in {"OPTIMAL", "FEASIBLE"}
                and hard_constraints_passed
            )
            reward = compute_reward(
                {
                    "scorable_offline": True,
                    "task_success": task_success,
                    "hard_constraint_satisfaction": hard_constraints_passed,
                    "hard_constraint_violation": not hard_constraints_passed,
                    "budget_compliance": check_map.get("budget_compliance"),
                    "time_feasibility": check_map.get("daily_driving_limit"),
                    "route_feasibility": all(
                        day.route_availability_status != "UNAVAILABLE"
                        for day in itinerary.days
                    ),
                    "preference_satisfaction": check_map.get("must_visit_places"),
                    "tool_call_count": 1,
                },
                candidate_available=bool(itinerary.days),
                max_tool_calls=1,
            )
            emit(
                client,
                "tool_result",
                {
                    "tool_name": "voyagemind.optimize_itinerary",
                    "status": "succeeded",
                    "duration_ms": int(elapsed_ms),
                    "solver_outcome": itinerary.solver_outcome,
                    "data_mode": itinerary.data_mode,
                },
            )
            emit(
                client,
                "observation",
                {
                    "candidate_available": bool(itinerary.days),
                    "solver_outcome": itinerary.solver_outcome,
                    "solver_status": itinerary.solver_status,
                    "model_feasibility_status": itinerary.model_feasibility_status,
                    "real_world_feasibility_status": itinerary.real_world_feasibility_status,
                    "day_count": len(itinerary.days),
                    "cities": [day.city for day in itinerary.days],
                    "estimated_total_minor": itinerary.total_budget_minor,
                    "currency": itinerary.currency,
                    "independent_checks": [item.model_dump(mode="json") for item in checks],
                    "data_mode": itinerary.data_mode,
                    "model_calls": 0,
                },
            )
            emit(
                client,
                "reward",
                {
                    "value": reward["value"],
                    "source": REWARD_VERSION,
                    "reason": reward["hard_gate"],
                    "method": reward["method"],
                    "components": reward["components"],
                },
            )


async def _wait_for_health(base_url: str, timeout_seconds: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    async with httpx.AsyncClient(timeout=1.0) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"{base_url}/healthz")
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
    raise TimeoutError("Agent Lightning gateway did not become healthy.")


async def _run(output: Path) -> dict[str, Any]:
    if os.name != "posix":
        raise RuntimeError("Agent Lightning runner_type=local requires WSL/Linux.")

    import uvicorn
    from agentlightning.client import AgentLightningAsyncClient
    from agentlightning.controller.local_reconciler import LocalReconciler
    from agentlightning.schemas import RolloutState
    from agentlightning.server.app import create_app
    from omegaconf import OmegaConf

    source_sha = _source_sha()
    api_key = f"vm-agl-local-{uuid4().hex}"
    app = create_app(
        {
            "key": api_key,
            "upstream_timeout_seconds": 15,
            "default_proxy": {
                "model_name": "not-used-in-cpu-probe",
                "train": {"temperature": 1.0},
                "val": {"temperature": 0.0},
                "include_log_probs": False,
                "include_routed_experts": False,
                "score_centering": {"enabled": False},
            },
        }
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = int(listener.getsockname()[1])
    base_url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    server_task = asyncio.create_task(server.serve())
    controller_task: asyncio.Task[None] | None = None
    reconciler: Any = None
    controller_shutdown = "NOT_STARTED"
    rollout_id = f"vm-agl-{uuid4().hex}"
    result: dict[str, Any] | None = None

    async def stop_controller() -> None:
        nonlocal controller_task, controller_shutdown, reconciler
        if reconciler is not None:
            reconciler.stop()
        if controller_task is not None:
            try:
                await asyncio.wait_for(controller_task, timeout=10)
                controller_shutdown = "CLEAN"
            except TimeoutError:
                controller_task.cancel()
                await asyncio.gather(controller_task, return_exceptions=True)
                controller_shutdown = "TIMED_OUT"
            except Exception as exc:  # record cleanup failures in the raw artifact
                controller_shutdown = f"ERROR: {type(exc).__name__}"
        controller_task = None
        reconciler = None

    try:
        await _wait_for_health(base_url)
        async with AsyncExitStack() as stack:
            api = AgentLightningAsyncClient(base_url=base_url, key=api_key)
            await stack.enter_async_context(api)
            # ExitStack runs callbacks in reverse registration order. This keeps
            # the API client open for LocalReconciler's final state reconciliation.
            stack.push_async_callback(stop_controller)
            create_response = await api.post(
                "/api/rollouts",
                json=[
                    {
                        "rollout_id": rollout_id,
                        "input": {
                            "data_id": PROBE_NAME,
                            "request": TASK,
                            "source_sha": source_sha,
                        },
                        "is_train": False,
                        "config": {
                            "timeout_seconds": 60,
                            "local": {
                                "agent_class": (
                                    "scripts.run_agent_lightning_native_probe:"
                                    "VoyageMindNativeProbeAgent"
                                ),
                                "env_map": {"VOYAGEMIND_AGL_INPUT": "input"},
                            },
                        },
                        "metadata": {
                            "probe": PROBE_NAME,
                            "strategy": "DETERMINISTIC_OR_TOOLS_BASELINE",
                            "model": "NOT_USED",
                            "model_calls": 0,
                            "dataset_split": "AGL_NATIVE_CPU_SMOKE",
                            "prompt_version": "NOT_USED",
                            "training_eligible": False,
                        },
                    }
                ],
            )
            create_response.raise_for_status()
            rollout_config = OmegaConf.create(
                {
                    "runner_type": "local",
                    "agl_server": {
                        "url": base_url,
                        "agent_url": base_url,
                        "key": api_key,
                    },
                    "local_runner": {"maximum_size": 1, "poll_interval": 0.1},
                }
            )
            reconciler = LocalReconciler(api=api, config=rollout_config)
            controller_task = asyncio.create_task(reconciler.run())

            deadline = time.monotonic() + 75
            final_rollout: dict[str, Any] | None = None
            while time.monotonic() < deadline:
                response = await api.get(f"/api/rollouts/{rollout_id}")
                response.raise_for_status()
                detail = response.json()
                final_rollout = detail["rollout"]
                if final_rollout["status"]["state"] in {
                    RolloutState.SUCCEEDED.value,
                    RolloutState.FAILED.value,
                }:
                    break
                await asyncio.sleep(0.1)
            if final_rollout is None or final_rollout["status"]["state"] not in {
                RolloutState.SUCCEEDED.value,
                RolloutState.FAILED.value,
            }:
                raise TimeoutError("Native AGL local rollout did not reach a terminal state.")
            event_response = await api.get(f"/api/rollouts/{rollout_id}/events")
            event_response.raise_for_status()
            events = event_response.json()
            if final_rollout["status"]["state"] != RolloutState.SUCCEEDED.value:
                raise RuntimeError(
                    f"Native AGL rollout failed: {final_rollout['status'].get('error_message')}"
                )
            reward_events = [event for event in events if event["event_type"] == "reward"]
            if len(reward_events) != 1:
                raise RuntimeError("Native AGL rollout did not record exactly one reward event.")

            result = {
                "study_id": PROBE_NAME,
                "status": "EXECUTED_OFFLINE_NATIVE_ROLLOUT",
                "agent_lightning_version": AGL_VERSION,
                "source_sha": source_sha,
                "rollout_id": rollout_id,
                "runner_type": "local",
                "host_environment": "WSL Linux",
                "python_version": sys.version.split()[0],
                "model": "NOT_USED",
                "model_calls": 0,
                "tool_calls": 1,
                "is_train": False,
                "training_eligible": False,
                "dataset_split": "AGL_NATIVE_CPU_SMOKE",
                "task": TASK,
                "rollout": final_rollout,
                "events": events,
                "reward": reward_events[0]["data"],
                "controller_shutdown": "PENDING",
                "limitations": [
                    "The rollout used VoyageMind's deterministic OR-Tools strategy and synthetic reference data.",
                    "No model_request event was generated; this is not an LLM trajectory or an RL training sample.",
                    "The Agent Lightning store was its package-provided in-memory store; the rollout is not durable across process exit.",
                    "No Agent Lightning optimizer, trainer, or model-weight update was executed.",
                    "Real-world routes, prices, availability, and transport schedules were not queried.",
                ],
            }
    finally:
        if reconciler is not None or controller_task is not None:
            await stop_controller()
        server.should_exit = True
        try:
            await asyncio.wait_for(server_task, timeout=10)
        except TimeoutError:
            server_task.cancel()
            await asyncio.gather(server_task, return_exceptions=True)
        if result is not None:
            result["controller_shutdown"] = controller_shutdown
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
    if result is None:
        raise RuntimeError("Native AGL rollout ended without a result artifact.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one offline Agent Lightning native rollout.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(_run(args.output))
    print(
        json.dumps(
            {
                "status": result["status"],
                "rollout_state": result["rollout"]["status"]["state"],
                "reward": result["reward"]["value"],
                "events": len(result["events"]),
                "model_calls": result["model_calls"],
                "tool_calls": result["tool_calls"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
