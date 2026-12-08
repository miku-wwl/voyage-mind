from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import re
import socket
import subprocess
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

AGL_VERSION = "1.0.3"
BATCH_ID = "voyagemind-v2.0-agentlightning-live-rollout-v1"
WINDOWS_PYTHON = r"D:\workshop\dec\voyage-mind\backend\.venv\Scripts\python.exe"
WINDOWS_HELPER = REPO_ROOT / "backend" / "scripts" / "run_agent_lightning_live_model_action.py"
PROTOCOL_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.1.0"
    / "closure-2026-12-08"
    / "AGENT_LIGHTNING_LIVE_ROLLOUT_V1_PROTOCOL.json"
)
PREPARED_PATH = Path(r"D:\workshop\dec\_voyagemind-final-critical-path\AGL_LIVE_PREPARED.json")
RESULT_PATH = (
    REPO_ROOT
    / "research"
    / "results"
    / "v1.1.0"
    / "closure-2026-12-08"
    / "AGENT_LIGHTNING_LIVE_ROLLOUT_V1_RESULTS.json"
)
EVENT_ALLOWLIST = {
    "tool_call",
    "tool_result",
    "observation",
    "reward",
    "voyagemind_task_started",
    "voyagemind_live_model_usage",
    "voyagemind_state_transition",
    "voyagemind_final_result",
    "voyagemind_failure",
}
SECRET_KEY_PATTERN = re.compile(
    r"(api.?key|secret|password|credential|authorization|cookie|access.?token|refresh.?token)",
    re.IGNORECASE,
)


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object in {path.name}.")
    return value


def _write_json(path: Path, payload: Mapping[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_identity() -> dict[str, str]:
    status = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    branch = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    sha = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if status or branch != "research/final-critical-path":
        raise RuntimeError("The live rollout requires the registered clean research branch.")
    return {"branch": branch, "source_sha": sha}


def _load_registration(prepared_path: Path) -> tuple[dict[str, Any], dict[str, Any], str]:
    protocol = _read_json(PROTOCOL_PATH)
    prepared = _read_json(prepared_path)
    protocol_sha256 = hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
    identity = _git_identity()
    if prepared.get("status") != "PREPARED_NOT_RUN":
        raise RuntimeError("The Agent Lightning study is not in its one-shot prepared state.")
    if prepared.get("batch_id") != BATCH_ID:
        raise RuntimeError("The prepared model batch does not match the registered batch.")
    if prepared.get("source_sha") != identity["source_sha"]:
        raise RuntimeError("The source changed after the live-study preflight.")
    if prepared.get("protocol_sha256") != protocol_sha256:
        raise RuntimeError("The registered protocol changed after preparation.")
    if protocol.get("execution_status") != "REGISTERED_NOT_RUN":
        raise RuntimeError("The one-shot protocol status is not registered and unused.")
    return protocol, prepared, identity["source_sha"]


def _check_runtime_environment(protocol: Mapping[str, Any]) -> tuple[str, str]:
    if os.name != "posix":
        raise RuntimeError("The Agent Lightning local controller must run inside WSL/Linux.")
    if importlib.metadata.version("agentlightning") != AGL_VERSION:
        raise RuntimeError("The installed Agent Lightning version does not match the protocol.")
    required = {
        "DEEPSEEK_API_KEY": None,
        "VOYAGEMIND_DATABASE_URL": "voyagemind_research_live_20261208",
        "VOYAGEMIND_MODEL_MODE": "LIVE_MODEL",
        "VOYAGEMIND_MODEL_PROVIDER": "DEEPSEEK_API",
        "VOYAGEMIND_MODEL_NAME": str(protocol["model"]),
        "VOYAGEMIND_API_BASE": str(protocol["api_base"]),
        "VOYAGEMIND_MODEL_PRICING_VERSION": str(protocol["pricing_version"]),
        "VOYAGEMIND_BUDGET_BATCH_ID": BATCH_ID,
        "VOYAGEMIND_MAX_COST_USD": str(protocol["per_run_cap_usd"]),
        "VOYAGEMIND_MAX_BATCH_COST_USD": str(protocol["batch_cap_usd"]),
        "VOYAGEMIND_MAX_OUTPUT_TOKENS": str(protocol["max_output_tokens"]),
    }
    for name, expected in required.items():
        value = os.environ.get(name)
        if not value or (expected is not None and expected not in value):
            raise RuntimeError(
                f"Required live-rollout environment setting is missing or incompatible: {name}."
            )
    for name in (
        "VOYAGEMIND_MODEL_INPUT_USD_PER_MILLION_TOKENS",
        "VOYAGEMIND_MODEL_OUTPUT_USD_PER_MILLION_TOKENS",
    ):
        if os.environ.get(name) != str(
            protocol["input_usd_per_million_tokens"]
            if name.endswith("INPUT_USD_PER_MILLION_TOKENS")
            else protocol["output_usd_per_million_tokens"]
        ):
            raise RuntimeError(f"Required live-rollout pricing setting is incompatible: {name}.")

    win_python = subprocess.run(
        ["wslpath", "-u", WINDOWS_PYTHON],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not Path(win_python).is_file():
        raise RuntimeError("The registered VoyageMind Windows Python helper is unavailable.")
    win_helper = subprocess.run(
        ["wslpath", "-w", str(WINDOWS_HELPER)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return win_python, win_helper


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if SECRET_KEY_PATTERN.search(str(key)) else _sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, str):
        return value[:20_000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:2_000]


def _clean_events(raw_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for event in raw_events:
        event_type = event.get("event_type")
        if event_type not in EVENT_ALLOWLIST:
            continue
        cleaned.append(
            {
                "event_type": event_type,
                "data": _sanitize(event.get("data", {})),
            }
        )
    return cleaned


class VoyageMindAgentLightningLiveAgent:
    """Native AGL local-runner worker with one metered VoyageMind provider action."""

    def run(self) -> None:
        from app.domain.schemas import TripRequest
        from app.learning.reward import compute_reward
        from app.planning.optimizer import (
            SolverConfiguration,
            optimize_itinerary,
            validate_itinerary,
        )
        from app.tools.simulated_environment import search_destinations

        payload = json.loads(os.environ["VOYAGEMIND_AGL_INPUT"])
        request = TripRequest.model_validate(payload["request"])
        run_id = str(payload["run_id"])
        event_url = os.environ["AGL_EVENT_URL"]
        headers = {"Authorization": f"Bearer {os.environ['AGL_KEY']}"}
        stage = "static_reference_lookup"

        def emit(client: httpx.Client, event_type: str, data: dict[str, Any]) -> None:
            response = client.post(
                event_url,
                headers=headers,
                json={"event_type": event_type, "data": data},
            )
            response.raise_for_status()

        with httpx.Client(timeout=10.0) as client:
            emit(
                client,
                "voyagemind_task_started",
                {
                    "study_id": payload["study_id"],
                    "task_id": payload["task_id"],
                    "source_sha": payload["source_sha"],
                    "run_id": run_id,
                    "model": payload["model"],
                    "training_eligible": False,
                },
            )
            try:
                emit(
                    client,
                    "tool_call",
                    {
                        "tool_name": "voyagemind.static_reference.search_destinations",
                        "arguments": {
                            "region": "South Island",
                            "data_mode": "STATIC_REFERENCE_DATA",
                        },
                    },
                )
                static_places = search_destinations("South Island", max_results=11)
                available_city_ids = [str(place["id"]) for place in static_places]
                if "queenstown" not in available_city_ids:
                    raise RuntimeError("The static reference catalog omitted Queenstown.")
                observation = {
                    "tool": "voyagemind.static_reference.search_destinations",
                    "data_mode": "STATIC_REFERENCE_DATA",
                    "facts": static_places,
                }
                emit(
                    client,
                    "tool_result",
                    {
                        "tool_name": "voyagemind.static_reference.search_destinations",
                        "status": "succeeded",
                        "result_count": len(static_places),
                        "city_ids": available_city_ids,
                        "data_mode": "STATIC_REFERENCE_DATA",
                    },
                )
                emit(
                    client,
                    "voyagemind_state_transition",
                    {
                        "from": "received",
                        "to": "candidate_generation",
                        "reason": "static reference evidence collected",
                    },
                )

                stage = "metered_deepseek_candidate_generation"
                emit(
                    client,
                    "tool_call",
                    {
                        "tool_name": "voyagemind.metered.deepseek_candidate_generation",
                        "arguments": {
                            "run_id": run_id,
                            "candidate_city_count": len(available_city_ids),
                        },
                    },
                )
                helper_input = json.dumps(
                    {
                        "request": request.model_dump(mode="json"),
                        "observations": [observation],
                        "available_city_ids": available_city_ids,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                result = subprocess.run(
                    [
                        payload["windows_python_posix"],
                        payload["windows_helper"],
                        "--mode",
                        "model",
                        "--run-id",
                        run_id,
                    ],
                    input=helper_input,
                    text=True,
                    capture_output=True,
                    timeout=50,
                    check=False,
                )
                if result.returncode != 0:
                    emit(
                        client,
                        "tool_result",
                        {
                            "tool_name": "voyagemind.metered.deepseek_candidate_generation",
                            "status": "failed",
                            "error_type": "ProviderActionFailed",
                        },
                    )
                    raise RuntimeError("The metered provider action did not complete cleanly.")
                model_action = json.loads(result.stdout)
                if model_action.get("status") != "SETTLED":
                    raise RuntimeError("The provider action did not return a settled usage record.")
                proposal = model_action.get("candidate_cities")
                if not isinstance(proposal, list) or not proposal:
                    raise RuntimeError("The provider returned no executable candidate city IDs.")
                if any(
                    not isinstance(city, str) or city not in available_city_ids for city in proposal
                ):
                    raise RuntimeError(
                        "The provider returned a city outside the supplied static references."
                    )
                candidate_cities = list(dict.fromkeys(proposal))
                if len(candidate_cities) > 11:
                    raise RuntimeError(
                        "The provider returned more cities than the registered schema permits."
                    )
                usage_event = {
                    "run_id": run_id,
                    "attempt_id": model_action["attempt_id"],
                    "provider": "DEEPSEEK_API",
                    "model": payload["model"],
                    "provider_request_id": model_action.get("provider_request_id"),
                    "provider_response_id": model_action.get("provider_response_id"),
                    "input_tokens": model_action.get("input_tokens"),
                    "output_tokens": model_action.get("output_tokens"),
                    "estimated_cost_usd": model_action["estimated_cost_usd"],
                    "pricing_version": model_action["pricing_version"],
                    "response_evidence_sha256": model_action["response_evidence_sha256"],
                    "candidate_city_count": len(candidate_cities),
                    "raw_model_output_in_event": False,
                    "native_model_proxy_trace": False,
                }
                emit(client, "voyagemind_live_model_usage", usage_event)
                emit(
                    client,
                    "tool_result",
                    {
                        "tool_name": "voyagemind.metered.deepseek_candidate_generation",
                        "status": "succeeded",
                        "candidate_city_count": len(candidate_cities),
                        "attempt_id": model_action["attempt_id"],
                    },
                )
                emit(
                    client,
                    "voyagemind_state_transition",
                    {
                        "from": "candidate_generation",
                        "to": "route_optimization",
                        "reason": "metered provider usage settled",
                    },
                )

                stage = "local_solver_and_independent_validation"
                emit(
                    client,
                    "tool_call",
                    {
                        "tool_name": "voyagemind.optimize_itinerary",
                        "arguments": {
                            "candidate_city_count": len(candidate_cities),
                            "solver": "OR-Tools CP-SAT",
                            "external_travel_api": False,
                        },
                    },
                )
                itinerary = optimize_itinerary(
                    request,
                    candidate_cities=candidate_cities,
                    solver_configuration=SolverConfiguration(
                        time_limit_seconds=1.0,
                        workers=1,
                        random_seed=20261208,
                    ),
                )
                checks = validate_itinerary(
                    request,
                    itinerary.days,
                    itinerary.total_budget_minor,
                )
                check_map = {item.name: item.passed for item in checks}
                checks_passed = all(item.passed for item in checks)
                task_success = itinerary.solver_outcome in {"OPTIMAL", "FEASIBLE"} and checks_passed
                reward = compute_reward(
                    {
                        "scorable_offline": True,
                        "task_success": task_success,
                        "hard_constraint_satisfaction": checks_passed,
                        "hard_constraint_violation": not checks_passed,
                        "budget_compliance": check_map.get("budget_compliance"),
                        "time_feasibility": check_map.get("daily_driving_limit"),
                        "route_feasibility": all(
                            day.route_availability_status != "UNAVAILABLE" for day in itinerary.days
                        ),
                        "preference_satisfaction": check_map.get("must_visit_places"),
                        "tool_call_count": 3,
                        "estimated_cost_usd": float(model_action["estimated_cost_usd"]),
                    },
                    candidate_available=bool(itinerary.days),
                    max_tool_calls=3,
                    cost_budget_usd=float(payload["per_run_cap_usd"]),
                )
                result_json = {
                    "task_id": payload["task_id"],
                    "strategy": "AGENT_LIGHTNING_NATIVE_LIVE_ROLLOUT",
                    "candidate_cities": candidate_cities,
                    "itinerary": itinerary.model_dump(mode="json"),
                    "validation": [item.model_dump(mode="json") for item in checks],
                    "reward": reward,
                    "evidence": {
                        "information_condition": payload["information_condition"],
                        "static_reference_city_count": len(static_places),
                        "model_calls": 1,
                        "provider_attempt_id": model_action["attempt_id"],
                        "estimated_cost_usd": model_action["estimated_cost_usd"],
                        "route_data_mode": itinerary.data_mode,
                        "route_source_mode": "SIMULATED_OR_REFERENCE_ONLY",
                        "live_route_or_price_claimed": False,
                        "hard_constraints_passed": checks_passed,
                    },
                }
                emit(
                    client,
                    "tool_result",
                    {
                        "tool_name": "voyagemind.optimize_itinerary",
                        "status": "succeeded",
                        "solver_outcome": itinerary.solver_outcome,
                        "independent_checks_passed": checks_passed,
                        "day_count": len(itinerary.days),
                        "route_data_mode": itinerary.data_mode,
                    },
                )
                emit(
                    client,
                    "observation",
                    {
                        "candidate_city_count": len(candidate_cities),
                        "solver_outcome": itinerary.solver_outcome,
                        "solver_status": itinerary.solver_status,
                        "real_world_feasibility_status": itinerary.real_world_feasibility_status,
                        "day_count": len(itinerary.days),
                        "independent_checks": [item.model_dump(mode="json") for item in checks],
                        "route_data_mode": itinerary.data_mode,
                        "model_calls": 1,
                    },
                )
                emit(
                    client,
                    "reward",
                    {
                        "value": reward["value"],
                        "source": reward["version"],
                        "reason": reward["hard_gate"],
                        "method": reward["method"],
                        "components": reward["components"],
                        "independent_validator": "app.planning.optimizer.validate_itinerary",
                    },
                )
                emit(
                    client,
                    "voyagemind_final_result",
                    result_json,
                )
                emit(
                    client,
                    "voyagemind_state_transition",
                    {
                        "from": "route_optimization",
                        "to": "validated",
                        "reason": "independent checks and reward recorded",
                    },
                )
            except Exception as exc:
                try:
                    emit(
                        client,
                        "voyagemind_failure",
                        {"stage": stage, "error_type": type(exc).__name__, "model_retry_count": 0},
                    )
                except httpx.HTTPError:
                    pass
                raise RuntimeError("The live Agent Lightning worker stopped safely.") from None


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
    raise TimeoutError("Agent Lightning local gateway did not become healthy.")


async def _call_finalize(
    prepared: Mapping[str, Any],
    payload: Mapping[str, Any],
    win_python_posix: str,
    win_helper: str,
) -> dict[str, Any]:
    result = subprocess.run(
        [
            win_python_posix,
            win_helper,
            "--mode",
            "finalize",
            "--run-id",
            str(prepared["run_id"]),
        ],
        input=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        text=True,
        capture_output=True,
        timeout=25,
        check=False,
    )
    if result.returncode != 0:
        return {"status": "ERROR", "error_type": "DatabaseFinalizeFailed"}
    try:
        body = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"status": "ERROR", "error_type": "InvalidFinalizeResponse"}
    return (
        body
        if isinstance(body, dict)
        else {"status": "ERROR", "error_type": "InvalidFinalizeResponse"}
    )


async def _run(output_path: Path, prepared_path: Path) -> dict[str, Any]:
    protocol, prepared, source_sha = _load_registration(prepared_path)
    win_python_posix, win_helper = _check_runtime_environment(protocol)
    server: Any = None
    server_task: asyncio.Task[None] | None = None
    reconciler: Any = None
    controller_task: asyncio.Task[None] | None = None
    controller_shutdown = "NOT_STARTED"
    rollout_id = f"vm-agl-live-{uuid4().hex}"
    rollout_state = "not_started"
    failure_type: str | None = None
    raw_events: list[dict[str, Any]] = []
    final_rollout: dict[str, Any] | None = None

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
            except Exception as exc:
                controller_shutdown = f"ERROR:{type(exc).__name__}"
        controller_task = None
        reconciler = None

    try:
        import uvicorn
        from agentlightning.client import AgentLightningAsyncClient
        from agentlightning.controller.local_reconciler import LocalReconciler
        from agentlightning.schemas import RolloutState
        from agentlightning.server.app import create_app
        from omegaconf import OmegaConf

        api_key = f"vm-agl-local-{uuid4().hex}"
        app = create_app(
            {
                "key": api_key,
                "upstream_timeout_seconds": 15,
                "default_proxy": {
                    "model_name": str(protocol["model"]),
                    "train": {"temperature": 0.0},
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
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        server_task = asyncio.create_task(server.serve())
        await _wait_for_health(base_url)
        async with AsyncExitStack() as stack:
            api = AgentLightningAsyncClient(base_url=base_url, key=api_key)
            await stack.enter_async_context(api)
            stack.push_async_callback(stop_controller)
            response = await api.post(
                "/api/rollouts",
                json=[
                    {
                        "rollout_id": rollout_id,
                        "input": {
                            "data_id": str(protocol["task_id"]),
                            "study_id": str(protocol["study_id"]),
                            "source_sha": source_sha,
                            "run_id": str(prepared["run_id"]),
                            "task_id": str(protocol["task_id"]),
                            "request": protocol["task"],
                            "model": protocol["model"],
                            "information_condition": protocol["information_condition"],
                            "per_run_cap_usd": str(protocol["per_run_cap_usd"]),
                            "windows_python_posix": win_python_posix,
                            "windows_helper": win_helper,
                        },
                        "is_train": False,
                        "config": {
                            "timeout_seconds": 75,
                            "local": {
                                "agent_class": (
                                    "scripts.run_agent_lightning_live_probe:"
                                    "VoyageMindAgentLightningLiveAgent"
                                ),
                                "env_map": {"VOYAGEMIND_AGL_INPUT": "input"},
                            },
                        },
                        "metadata": {
                            "study_id": str(protocol["study_id"]),
                            "task_id": str(protocol["task_id"]),
                            "strategy": "AGENT_LIGHTNING_NATIVE_LIVE_ROLLOUT",
                            "provider": "DEEPSEEK_API",
                            "model": protocol["model"],
                            "model_call_limit": 1,
                            "model_retry_limit": 0,
                            "model_proxy_trace": False,
                            "training_eligible": False,
                        },
                    }
                ],
            )
            response.raise_for_status()
            controller_config = OmegaConf.create(
                {
                    "runner_type": "local",
                    "agl_server": {"url": base_url, "agent_url": base_url, "key": api_key},
                    "local_runner": {"maximum_size": 1, "poll_interval": 0.1},
                }
            )
            reconciler = LocalReconciler(api=api, config=controller_config)
            controller_task = asyncio.create_task(reconciler.run())
            deadline = time.monotonic() + 105
            while time.monotonic() < deadline:
                detail_response = await api.get(f"/api/rollouts/{rollout_id}")
                detail_response.raise_for_status()
                detail = detail_response.json()
                final_rollout = detail.get("rollout")
                state = (
                    final_rollout.get("status", {}).get("state")
                    if isinstance(final_rollout, dict)
                    else None
                )
                if state in {RolloutState.SUCCEEDED.value, RolloutState.FAILED.value}:
                    rollout_state = str(state)
                    break
                await asyncio.sleep(0.1)
            if final_rollout is None or rollout_state == "not_started":
                raise TimeoutError("Native Agent Lightning rollout did not reach a terminal state.")
            event_response = await api.get(f"/api/rollouts/{rollout_id}/events")
            event_response.raise_for_status()
            events_body = event_response.json()
            raw_events = events_body if isinstance(events_body, list) else []
            if rollout_state != RolloutState.SUCCEEDED.value:
                failure_type = "NativeRolloutFailed"
    except Exception as exc:
        failure_type = failure_type or type(exc).__name__
    finally:
        if reconciler is not None or controller_task is not None:
            await stop_controller()
        if server is not None:
            server.should_exit = True
        if server_task is not None:
            try:
                await asyncio.wait_for(server_task, timeout=10)
            except TimeoutError:
                server_task.cancel()
                await asyncio.gather(server_task, return_exceptions=True)

    events = _clean_events(raw_events)
    reward_events = [item for item in events if item["event_type"] == "reward"]
    usage_events = [item for item in events if item["event_type"] == "voyagemind_live_model_usage"]
    final_events = [item for item in events if item["event_type"] == "voyagemind_final_result"]
    final_result = final_events[-1]["data"] if final_events else None
    validation = final_result.get("validation") if isinstance(final_result, dict) else None
    independent_reward_verified = bool(
        rollout_state == "succeeded"
        and len(reward_events) == 1
        and len(usage_events) == 1
        and isinstance(validation, list)
        and validation
        and isinstance(final_result.get("reward"), dict)
        and final_result["reward"].get("version") == "voyagemind-reward-v1"
    )
    if rollout_state == "succeeded" and not independent_reward_verified:
        failure_type = failure_type or "RequiredNativeEvidenceMissing"

    final_payload = {
        "study_id": protocol["study_id"],
        "rollout_id": rollout_id,
        "rollout_state": "succeeded"
        if rollout_state == "succeeded" and failure_type is None
        else "failed",
        "independent_reward_verified": independent_reward_verified,
        "final_result": final_result,
        "validation": validation,
        "events": events,
    }
    database_finalization = await _call_finalize(
        prepared, final_payload, win_python_posix, win_helper
    )
    status = (
        "EXECUTED_NATIVE_LIVE_ROLLOUT"
        if database_finalization.get("status") == "completed"
        else "EXECUTED_NATIVE_LIVE_ROLLOUT_FAILED"
    )
    if failure_type is not None:
        status = "EXECUTED_NATIVE_LIVE_ROLLOUT_FAILED"
    result_artifact = {
        "study_id": protocol["study_id"],
        "task_id": protocol["task_id"],
        "protocol_version": protocol["protocol_version"],
        "agent_lightning_version": AGL_VERSION,
        "status": status,
        "source_sha": source_sha,
        "protocol_sha256": hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest(),
        "batch_id": BATCH_ID,
        "trip_id": prepared["trip_id"],
        "run_id": prepared["run_id"],
        "rollout_id": rollout_id,
        "runner_type": "local",
        "controller_shutdown": controller_shutdown,
        "rollout_state": rollout_state,
        "failure_type": failure_type,
        "is_train": False,
        "training_eligible": False,
        "model_calls": int(database_finalization.get("attempt_count", len(usage_events))),
        "model_retry_limit": 0,
        "model_proxy_trace": False,
        "provider_usage_event_count": len(usage_events),
        "tool_event_count": sum(1 for item in events if item["event_type"] == "tool_call"),
        "reward_event_count": len(reward_events),
        "independent_reward_verified": independent_reward_verified,
        "events": events,
        "final_result": final_result,
        "database_finalization": database_finalization,
        "limitations": [
            "The one live rollout measures integration, not optimization, comparison, training, or blind evaluation.",
            "The DeepSeek request used VoyageMind's metered provider helper as a tool action, not the Agent Lightning model proxy.",
            "The Agent Lightning store is process-local; the sanitized event trace is preserved in this artifact and the VoyageMind PostgreSQL AgentRun.",
            "The itinerary uses static city references and simulated route/cost facts; no live travel API was queried.",
            "No token IDs, log probabilities, model checkpoint, or training eligibility are claimed.",
        ],
    }
    _write_json(output_path, result_artifact)
    return result_artifact


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run one registered Agent Lightning live-model rollout."
    )
    parser.add_argument("--prepared", type=Path, default=PREPARED_PATH)
    parser.add_argument("--output", type=Path, default=RESULT_PATH)
    args = parser.parse_args()
    try:
        result = asyncio.run(_run(args.output, args.prepared))
    except Exception as exc:
        payload = {
            "study_id": "voyagemind-agent-lightning-deepseek-live-rollout-v1",
            "status": "FAILED_BEFORE_OR_DURING_ROLLOUT",
            "failure_type": type(exc).__name__,
            "model_calls": None,
            "model_call_count_status": "RECONCILE_WITH_DATABASE",
            "training_eligible": False,
        }
        _write_json(args.output, payload)
        print(json.dumps({"status": payload["status"], "failure_type": payload["failure_type"]}))
        raise SystemExit(1) from None
    print(
        json.dumps(
            {
                "status": result["status"],
                "rollout_state": result["rollout_state"],
                "model_calls": result["model_calls"],
                "tool_events": result["tool_event_count"],
                "reward_events": result["reward_event_count"],
                "controller_shutdown": result["controller_shutdown"],
                "database_run_status": result["database_finalization"].get("status"),
            },
            sort_keys=True,
        )
    )
    if result["status"] != "EXECUTED_NATIVE_LIVE_ROLLOUT":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
