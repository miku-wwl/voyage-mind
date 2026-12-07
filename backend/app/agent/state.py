from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    schema_version: int
    run_id: str
    trip_id: str
    request: dict[str, Any]
    planning_observations: list[dict[str, Any]]
    messages: Annotated[list[AnyMessage], add_messages]
    step: int
    tool_call_count: int
    tool_limit_finalization_used: bool
    observations: list[dict[str, Any]]
    simulated_tool_failures: dict[str, int]
    simulated_tool_failure_once: bool
    simulated_tool_result_injections: dict[str, str]
    candidate_cities: list[str]
    assumptions: list[str]
    itinerary: dict[str, Any]
    validation_results: list[dict[str, Any]]
    reflection_history: list[dict[str, Any]]
    candidate_history: list[dict[str, Any]]
    missing_information: list[str]
    replan_count: int
    status: str
    solver_outcome: str
    failure_reason: str | None
