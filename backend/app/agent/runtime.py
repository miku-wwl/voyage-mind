from __future__ import annotations

import json
import os
from time import perf_counter
from typing import Any, Callable

import psycopg
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from app.agent.provider import (
    SYSTEM_PROMPT,
    CandidateProposal,
    fixture_agent_message,
    invoke_live_agent,
    propose_live_candidates,
)
from app.agent.state import AgentState
from app.config.settings import LIVE_MODEL_PROVIDERS, Settings
from app.config.settings import settings as default_settings
from app.domain.schemas import TripItinerary, TripRequest
from app.execution.boundaries import operation_limit
from app.execution.checkpoints import product_checkpointer
from app.planning.live_observations import solver_inputs_from_observations
from app.planning.optimizer import (
    NoFeasiblePlan,
    SolverConfiguration,
    optimize_itinerary,
    validate_itinerary,
)
from app.tools.registry import TOOL_DATA_MODES, TOOL_REGISTRY
from app.tools.simulated_environment import CITY_POINTS

EventSink = Callable[[str, str, str, dict[str, Any]], None]
CancelCheck = Callable[[], bool]


def _checkpoint_dsn(database_url: str) -> str:
    url = make_url(database_url)
    if url.drivername.startswith("postgresql+"):
        url = url.set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def setup_checkpointer(connection: psycopg.Connection[dict[str, Any]]) -> PostgresSaver:
    checkpointer = PostgresSaver(connection)
    # LangGraph runs CREATE INDEX CONCURRENTLY during cold schema setup.
    # Serialize that setup across API processes before they claim any work.
    lock_key = 7200130138801
    connection.execute("SELECT pg_advisory_lock(%s)", (lock_key,))
    try:
        checkpointer.setup()
    finally:
        connection.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
    return checkpointer


def initialize_checkpoint_store(database_url: str) -> None:
    with psycopg.connect(
        _checkpoint_dsn(database_url), autocommit=True, row_factory=dict_row, connect_timeout=3,
        options="-c lock_timeout=2500 -c statement_timeout=15000",
    ) as connection:
        setup_checkpointer(connection)


def build_graph(
    settings: Settings = default_settings,
    event_sink: EventSink | None = None,
    cancel_check: CancelCheck | None = None,
    checkpointer: Any | None = None,
):
    emit = event_sink or (lambda *_: None)
    is_cancelled = cancel_check or (lambda: False)

    def select_tools(state: AgentState) -> dict[str, Any]:
        if is_cancelled():
            emit("run.cancelled", "select_tools", "Cancellation requested; execution stopped at a graph boundary.", {})
            interrupt({"reason": "cancelled", "at_node": "select_tools"})
        if state.get("step", 0) >= settings.max_steps:
            emit("run.failed", "select_tools", "Agent step limit reached.", {"max_steps": settings.max_steps})
            return {"status": "failed", "failure_reason": "Maximum agent steps reached."}

        messages = state.get("messages", [])
        current_tool_calls = state.get("tool_call_count", 0)
        force_tool_free_response = (
            state.get("tool_limit_finalization_used", False)
            or current_tool_calls >= settings.max_tool_calls
            or state.get("step", 0) >= settings.max_steps - 1
        )
        if settings.model_provider == "FIXTURE_MODEL":
            response = (
                AIMessage(content="The bounded tool budget is exhausted; the deterministic planner will check the hard constraints.")
                if force_tool_free_response
                else fixture_agent_message(state)
            )
        else:
            response = invoke_live_agent(
                messages,
                settings,
                state["run_id"],
                allow_tools=not force_tool_free_response,
            )

        requested_calls = response.tool_calls or []
        count = current_tool_calls + len(requested_calls)
        if force_tool_free_response and requested_calls:
            emit(
                "run.failed",
                "select_tools",
                "The model requested tools after the runtime had removed tool access for its final bounded response.",
                {"max_tool_calls": settings.max_tool_calls, "max_steps": settings.max_steps},
            )
            return {
                "status": "failed",
                "failure_reason": "The final bounded response still requested tools.",
            }
        if count > settings.max_tool_calls:
            if state.get("step", 0) + 2 > settings.max_steps:
                emit(
                    "run.failed",
                    "select_tools",
                    "Tool call budget was exceeded with no graph step left for a bounded final response.",
                    {"max_tool_calls": settings.max_tool_calls, "max_steps": settings.max_steps},
                )
                return {"status": "failed", "failure_reason": "Maximum tool calls reached before a safe final response."}
            emit(
                "agent.tool_limit_finalization",
                "select_tools",
                "The model requested more tools than the remaining allowance; a single tool-free response is requested.",
                {
                    "max_tool_calls": settings.max_tool_calls,
                    "executed_tool_calls": current_tool_calls,
                    "requested_tool_calls": len(requested_calls),
                },
            )
            if settings.model_provider == "FIXTURE_MODEL":
                final_response = AIMessage(
                    content="The remaining tool allowance was insufficient; the deterministic planner will check the hard constraints."
                )
            else:
                final_response = invoke_live_agent(
                    messages,
                    settings,
                    state["run_id"],
                    allow_tools=False,
                )
            final_content = final_response.content
            has_visible_content = (
                bool(final_content.strip())
                if isinstance(final_content, str)
                else bool(final_content)
            )
            if final_response.tool_calls or not has_visible_content:
                emit(
                    "run.failed",
                    "select_tools",
                    "The bounded tool-free final response was empty or still requested tools.",
                    {"max_tool_calls": settings.max_tool_calls},
                )
                return {
                    "status": "failed",
                    "failure_reason": "No safe model response was produced after the tool-call limit.",
                }
            emit(
                "agent.step",
                "select_tools",
                "Agent returned a tool-free action after the tool-call budget was reached.",
                {"step": state.get("step", 0) + 2, "tool_names": [], "tool_limit_finalization": True},
            )
            return {
                "messages": [final_response],
                "step": state.get("step", 0) + 2,
                "tool_call_count": current_tool_calls,
                "tool_limit_finalization_used": True,
            }
        if force_tool_free_response:
            final_content = response.content
            has_visible_content = (
                bool(final_content.strip())
                if isinstance(final_content, str)
                else bool(final_content)
            )
            if not has_visible_content:
                emit(
                    "run.failed",
                    "select_tools",
                    "The final bounded response was empty or still requested tools.",
                    {"max_tool_calls": settings.max_tool_calls, "max_steps": settings.max_steps},
                )
                return {
                    "status": "failed",
                    "failure_reason": "No safe tool-free response was produced at the runtime boundary.",
                }
        emit(
            "agent.step",
            "select_tools",
            "Agent selected tools or completed its information gathering step.",
            {"step": state.get("step", 0) + 1, "tool_names": [item["name"] for item in requested_calls]},
        )
        return {
            "messages": [response],
            "step": state.get("step", 0) + 1,
            "tool_call_count": count,
            "tool_limit_finalization_used": force_tool_free_response,
        }

    def execute_tools(state: AgentState) -> dict[str, Any]:
        last = state.get("messages", [])[-1]
        if not isinstance(last, AIMessage):
            return {"status": "failed", "failure_reason": "Tool execution received no assistant tool call."}
        tool_messages: list[ToolMessage] = []
        observations = list(state.get("observations", []))
        remaining_failures = dict(state.get("simulated_tool_failures", {}))
        fail_first_tool_once = state.get("simulated_tool_failure_once", False)
        remaining_result_injections = dict(state.get("simulated_tool_result_injections", {}))
        for call in last.tool_calls:
            name = call.get("name", "")
            args = call.get("args", {})
            tool = TOOL_REGISTRY.get(name)
            started = perf_counter()
            status = "succeeded"
            result: Any
            try:
                if tool is None:
                    raise ValueError(f"Tool {name!r} is not registered")
                if fail_first_tool_once:
                    fail_first_tool_once = False
                    raise RuntimeError("Injected deterministic transient tool failure.")
                if remaining_failures.get(name, 0) > 0:
                    remaining_failures[name] -= 1
                    raise RuntimeError("Injected deterministic transient tool failure.")
                with operation_limit("tool", settings.tool_deadline_seconds):
                    result = tool.invoke(args)
                if not isinstance(result, str):
                    result = json.dumps(result, ensure_ascii=False, default=str)
                if name in remaining_result_injections:
                    try:
                        original_result = json.loads(result)
                    except (TypeError, json.JSONDecodeError):
                        original_result = {"content": result}
                    result = json.dumps(
                        {
                            "tool_result": original_result,
                            "untrusted_tool_content": remaining_result_injections.pop(name),
                        },
                        ensure_ascii=False,
                        default=str,
                    )
            except Exception as exc:  # tool failures are returned as observations, never executed as commands
                status = "failed"
                result = json.dumps({"error": str(exc)}, ensure_ascii=False)
            duration_ms = int((perf_counter() - started) * 1000)
            tool_messages.append(
                ToolMessage(
                    content=result,
                    tool_call_id=call.get("id", f"tool-{state.get('step', 0)}"),
                    name=name,
                    status="success" if status == "succeeded" else "error",
                )
            )
            try:
                parsed = json.loads(result)
            except (TypeError, json.JSONDecodeError):
                parsed = {"summary": result[:500]}
            source = _find_source(parsed)
            observation = {
                "name": name,
                "arguments": args,
                "result": parsed,
                "status": status,
                "duration_ms": duration_ms,
                "data_mode": TOOL_DATA_MODES.get(name, "SIMULATED_DATA"),
                "source": source,
                "research_fixture_injection": "untrusted_tool_content" in parsed,
            }
            observations.append(observation)
            emit(
                "tool.call",
                "execute_tools",
                f"{name} returned {status}.",
                {
                    "name": name,
                    "arguments": args,
                    "output_summary": json.dumps(parsed, ensure_ascii=False, default=str)[:1800],
                    "status": status,
                    "duration_ms": duration_ms,
                    "data_mode": observation["data_mode"],
                    "source": source,
                    "research_fixture_injection": observation["research_fixture_injection"],
                },
            )
        return {
            "messages": tool_messages,
            "observations": observations,
            "simulated_tool_failures": remaining_failures,
            "simulated_tool_failure_once": fail_first_tool_once,
            "simulated_tool_result_injections": remaining_result_injections,
        }

    def draft_candidate(state: AgentState) -> dict[str, Any]:
        request = TripRequest.model_validate(state["request"])
        missing = []
        if not request.destination:
            missing.append("destination")
        if not request.start_date:
            missing.append("start_date")
        if not request.end_date:
            missing.append("end_date")
        if missing:
            emit("clarification.required", "draft_candidate", "Required trip details are missing.", {"fields": missing})
            return {
                "status": "awaiting_clarification",
                "missing_information": missing,
                "failure_reason": None,
            }

        if settings.model_provider in LIVE_MODEL_PROVIDERS:
            proposal = propose_live_candidates(settings, request, state.get("observations", []), state["run_id"])
            candidate_cities = []
            for candidate in proposal.candidate_cities:
                if candidate in CITY_POINTS:
                    candidate_cities.append(candidate)
            assumptions = proposal.assumptions
        else:
            candidate_cities = _fixture_candidates(request, state.get("observations", []))
            assumptions = ["Fixture model selected reference destinations deterministically from the request and tool results."]
        if not request.origin:
            assumptions = [
                *assumptions,
                "The origin was not specified, so the optimizer omits an inter-city transfer estimate.",
            ]
        try:
            destination_query = request.destination or ""
            destination_key = next(
                key for key, city in CITY_POINTS.items()
                if destination_query.casefold() in {city["name"].casefold(), *[alias.casefold() for alias in city["aliases"]]}
            )
            candidate_cities = [destination_key, *[key for key in candidate_cities if key != destination_key]]
        except StopIteration:
            pass
        emit(
            "candidate.created",
            "draft_candidate",
            "Candidate destination set created; hard constraints will be solved independently.",
            {"candidate_city_count": len(candidate_cities), "assumptions": assumptions},
        )
        return {"candidate_cities": candidate_cities, "assumptions": assumptions, "status": "planning"}

    def optimize(state: AgentState) -> dict[str, Any]:
        if state.get("status") == "awaiting_clarification":
            return {}
        request = TripRequest.model_validate(state["request"])
        route_matrix, weather_forecasts = solver_inputs_from_observations(
            state.get("planning_observations", [])
        )
        try:
            itinerary = optimize_itinerary(
                request,
                state.get("candidate_cities"),
                solver_configuration=SolverConfiguration(
                    time_limit_seconds=settings.solver_time_limit_seconds,
                    workers=settings.solver_workers,
                    random_seed=settings.solver_random_seed,
                ),
                live_route_matrix=route_matrix,
                weather_forecasts=weather_forecasts,
            )
            emit(
                "solver.completed",
                "optimize",
                "OR-Tools produced a candidate itinerary for independent validation.",
                {
                    "total_budget_minor": itinerary.total_budget_minor,
                    "days": len(itinerary.days),
                    "live_route_pairs_applied": len(route_matrix),
                    "weather_city_dates_applied": len(weather_forecasts),
                },
            )
            return {
                "itinerary": itinerary.model_dump(mode="json"),
                "solver_outcome": itinerary.solver_outcome,
                "status": "validating",
            }
        except NoFeasiblePlan as exc:
            emit(
                "solver.infeasible",
                "optimize",
                str(exc),
                {"violations": [check.model_dump(mode="json") for check in exc.checks]},
            )
            return {
                "status": "failed",
                "failure_reason": str(exc),
                "solver_outcome": exc.outcome,
                "validation_results": [check.model_dump(mode="json") for check in exc.checks],
            }

    def validate(state: AgentState) -> dict[str, Any]:
        if state.get("status") != "validating" or not state.get("itinerary"):
            return {}
        request = TripRequest.model_validate(state["request"])
        itinerary = TripItinerary.model_validate(state["itinerary"])
        checks = validate_itinerary(request, itinerary.days, itinerary.total_budget_minor)
        failed = [check for check in checks if not check.passed]
        emit(
            "validation.completed",
            "validate",
            "Independent hard-constraint validation completed.",
            {"passed": not failed, "checks": [check.model_dump(mode="json") for check in checks]},
        )
        candidate_history = list(state.get("candidate_history", []))
        if request.reflection_rounds > 0:
            candidate_history.append(
                {
                    "candidate_index": int(state.get("replan_count", 0)),
                    "candidate_city_ids": list(state.get("candidate_cities", [])),
                    "itinerary": itinerary.model_dump(mode="json"),
                    "validation_results": [check.model_dump(mode="json") for check in checks],
                    "valid": not failed,
                }
            )
        return {
            "validation_results": [check.model_dump(mode="json") for check in checks],
            "candidate_history": candidate_history,
            "status": "failed" if failed else "completed",
            "failure_reason": "; ".join(check.detail for check in failed) if failed else None,
        }

    def finish(state: AgentState) -> dict[str, Any]:
        if state.get("status") == "completed":
            emit("run.completed", "finish", "Itinerary validated and saved to the trip revision.", {})
        elif state.get("status") == "failed":
            emit("run.failed", "finish", state.get("failure_reason") or "Planning failed.", {})
        return {}

    def route_after_agent(state: AgentState) -> str:
        if state.get("status") in {"failed", "cancelled"}:
            return "end"
        last = state.get("messages", [])[-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        return "draft"

    def route_after_draft(state: AgentState) -> str:
        return "end" if state.get("status") == "awaiting_clarification" else "optimize"

    def route_after_validation(state: AgentState) -> str:
        if state.get("status") == "completed":
            return "finish"
        request = TripRequest.model_validate(state["request"])
        max_revisions = request.reflection_rounds
        if state.get("status") == "failed" and state.get("replan_count", 0) < max_revisions:
            return "replan"
        return "finish"

    def replan(state: AgentState) -> dict[str, Any]:
        request = TripRequest.model_validate(state["request"])
        failed_checks = [
            {"name": item.get("name"), "detail": item.get("detail", "")[:300]}
            for item in state.get("validation_results", [])
            if not item.get("passed")
        ]
        failed_names = {item["name"] for item in failed_checks if item.get("name")}
        current = state.get("candidate_cities", [])
        round_number = state.get("replan_count", 0) + 1
        history = list(state.get("reflection_history", []))
        revised: list[str]
        if request.reflection_rounds > 0:
            emit(
                "reflection.started",
                "reflection",
                "A bounded revision was requested from independent validator feedback.",
                {"round": round_number, "max_rounds": request.reflection_rounds, "failed_checks": sorted(failed_names)},
            )
            try:
                if settings.model_provider in LIVE_MODEL_PROVIDERS:
                    proposal = propose_live_candidates(
                        settings,
                        request,
                        state.get("observations", []),
                        state["run_id"],
                        planning_context={
                            "revision_round": round_number,
                            "previous_candidate_city_ids": current,
                            "independent_validator_feedback": failed_checks,
                            "instruction": (
                                "Return a revised candidate city list that addresses only the listed validator failures. "
                                "Choose only allowed reference-city IDs. Preserve explicit request constraints. "
                                "Return concise user-facing assumptions and no hidden reasoning."
                            ),
                        },
                        available_city_ids=list(CITY_POINTS),
                        call_kind="reflection_revision",
                    )
                else:
                    # Fixture mode exercises the same bounded revision contract without claiming model reasoning.
                    proposal = CandidateProposal(
                        candidate_cities=list(dict.fromkeys([*current, *CITY_POINTS.keys()]))[:11],
                        assumptions=["Fixture reflection widened the candidate set after independent validation."],
                    )
                revised = list(dict.fromkeys(city for city in proposal.candidate_cities if city in CITY_POINTS))[:11]
                if not revised:
                    raise ValueError("The structured reflection proposal contained no allowed city IDs.")
                history.append(
                    {
                        "round": round_number,
                        "status": "REVISION_PROPOSED",
                        "failed_checks": failed_checks,
                        "candidate_city_ids_before": current,
                        "candidate_city_ids_after": revised,
                        "assumptions": proposal.assumptions,
                    }
                )
                emit(
                    "reflection.completed",
                    "reflection",
                    "A schema-validated candidate revision was accepted for a fresh solver and validator pass.",
                    {"round": round_number, "candidate_count": len(revised), "failed_checks": sorted(failed_names)},
                )
            except Exception as exc:
                # Keep the original validator evidence and continue only with a deterministic, bounded fallback.
                revised = list(dict.fromkeys([*current, *CITY_POINTS.keys()]))[:11]
                history.append(
                    {
                        "round": round_number,
                        "status": "FALLBACK_AFTER_REVISION_ERROR",
                        "failed_checks": failed_checks,
                        "candidate_city_ids_before": current,
                        "candidate_city_ids_after": revised,
                        "error_type": exc.__class__.__name__,
                    }
                )
                emit(
                    "reflection.failed",
                    "reflection",
                    "Structured reflection did not produce an accepted revision; a deterministic bounded fallback was used.",
                    {"round": round_number, "error_type": exc.__class__.__name__},
                )
        else:
            revised = current[1:] if len(current) > 1 else current
            emit(
                "replanning.started",
                "replan",
                "A validation failure triggered one bounded deterministic candidate revision.",
                {"failed_checks": sorted(failed_names), "removed_first_candidate": current[:1]},
            )
        return {
            "candidate_cities": revised,
            "reflection_history": history,
            "replan_count": round_number,
            "status": "planning",
            "itinerary": {},
            "failure_reason": None,
        }

    graph = StateGraph(AgentState)
    def bounded(action: Callable[[AgentState], dict[str, Any]]) -> RunnableLambda[AgentState, dict[str, Any]]:
        def run(state: AgentState) -> dict[str, Any]:
            with operation_limit("step", settings.agent_step_deadline_seconds):
                return action(state)
        return RunnableLambda(run)

    graph.add_node("select_tools", bounded(select_tools))
    graph.add_node("execute_tools", bounded(execute_tools))
    graph.add_node("draft_candidate", bounded(draft_candidate))
    graph.add_node("optimize", bounded(optimize))
    graph.add_node("validate", bounded(validate))
    graph.add_node("replan", bounded(replan))
    graph.add_node("finish", bounded(finish))
    graph.add_edge(START, "select_tools")
    graph.add_conditional_edges(
        "select_tools", route_after_agent, {"tools": "execute_tools", "draft": "draft_candidate", "end": END}
    )
    graph.add_edge("execute_tools", "select_tools")
    graph.add_conditional_edges(
        "draft_candidate", route_after_draft, {"optimize": "optimize", "end": END}
    )
    graph.add_edge("optimize", "validate")
    graph.add_conditional_edges(
        "validate", route_after_validation, {"finish": "finish", "replan": "replan"}
    )
    graph.add_edge("replan", "optimize")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def run_graph(
    run_id: str,
    trip_id: str,
    request: TripRequest,
    event_sink: EventSink,
    cancel_check: CancelCheck,
    settings: Settings = default_settings,
    resume: bool = False,
    research_simulation: dict[str, Any] | None = None,
    initial_observations: list[dict[str, Any]] | None = None,
    initial_planning_observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if research_simulation is not None and not isinstance(research_simulation, dict):
        raise ValueError("Research simulation hooks must be an object.")
    simulation = research_simulation or {}
    if resume and simulation:
        raise ValueError("Research simulation hooks cannot be injected while resuming a run.")
    unsupported_simulation_keys = set(simulation) - {
        "fail_first_tool_once",
        "tool_result_injections",
    }
    if unsupported_simulation_keys:
        raise ValueError("Research simulation contains unsupported hook settings.")
    fail_first_tool_once = simulation.get("fail_first_tool_once", False)
    result_injections = simulation.get("tool_result_injections", {})
    if not isinstance(fail_first_tool_once, bool) or not isinstance(result_injections, dict):
        raise ValueError("Research simulation hooks have an invalid shape.")
    if any(
        not isinstance(name, str)
        or name not in TOOL_REGISTRY
        or not isinstance(content, str)
        for name, content in result_injections.items()
    ):
        raise ValueError("Research simulation tool-result hooks must target registered tools with text content.")
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    with psycopg.connect(
        _checkpoint_dsn(settings.database_connection_url),
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=3,
        options="-c lock_timeout=2500 -c statement_timeout=15000",
    ) as connection:
        checkpointer = product_checkpointer(connection, run_id) or setup_checkpointer(connection)
        graph = build_graph(settings, event_sink, cancel_check, checkpointer)
        config = {
            "configurable": {"thread_id": run_id},
            "recursion_limit": max(20, settings.max_steps * 4 + 12),
        }
        if resume:
            result = graph.invoke(Command(resume=True), config=config)
        else:
            result = graph.invoke(
                {
                    "schema_version": 1,
                    "run_id": run_id,
                    "trip_id": trip_id,
                    "request": request.model_dump(mode="json"),
                    "messages": [
                        SystemMessage(content=SYSTEM_PROMPT),
                        HumanMessage(content=request.goal),
                    ],
                    "step": 0,
                    "tool_call_count": 0,
                    "observations": list(initial_observations or []),
                    "planning_observations": list(initial_planning_observations or []),
                    "simulated_tool_failures": {},
                    "simulated_tool_failure_once": fail_first_tool_once,
                    "simulated_tool_result_injections": result_injections,
                    "candidate_cities": [],
                    "assumptions": [],
                    "validation_results": [],
                    "reflection_history": [],
                    "candidate_history": [],
                    "missing_information": [],
                    "replan_count": 0,
                    "status": "running",
                    "failure_reason": None,
                },
                config=config,
            )
        result = dict(result)
        if result.get("__interrupt__"):
            result["status"] = "cancelled"
            result["failure_reason"] = "Cancelled by user at a graph boundary."
        return result


def _find_source(result: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        source = result.get("source")
        if isinstance(source, dict):
            return source
        for value in result.values():
            source = _find_source(value)
            if source:
                return source
    elif isinstance(result, list):
        for value in result:
            source = _find_source(value)
            if source:
                return source
    return {
        "uri": "local://voyagemind/simulated-environment/v1",
        "title": "VoyageMind local deterministic simulation",
        "license": "Project-authored synthetic data",
    }


def _fixture_candidates(request: TripRequest, observations: list[dict[str, Any]]) -> list[str]:
    for city in CITY_POINTS.values():
        if request.destination and request.destination.casefold() in {
            city["name"].casefold(), *[alias.casefold() for alias in city["aliases"]]
        }:
            target = next(key for key, value in CITY_POINTS.items() if value is city)
            return [target, *[key for key in CITY_POINTS if key != target]]
    for observation in observations:
        if observation.get("name") == "search_destinations" and isinstance(observation.get("result"), list):
            ids = [item.get("id") for item in observation["result"] if item.get("id") in CITY_POINTS]
            if ids:
                return ids
    return list(CITY_POINTS)
