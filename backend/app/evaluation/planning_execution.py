from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.agent.plan_schemas import ExecutionPlanProposal, ExecutionPlanStep
from app.tools.registry import TOOL_REGISTRY


def validate_execution_plan(
    proposal: ExecutionPlanProposal,
    *,
    expected_revision: int,
    completed_step_ids: Sequence[str] = (),
    existing_step_ids: Sequence[str] = (),
) -> ExecutionPlanProposal:
    """Validate tool, arguments, status, and dependency semantics before execution."""
    if proposal.revision_number != expected_revision:
        raise ValueError("Plan revision number does not match the runtime state.")
    if any(step.status != "PENDING" for step in proposal.steps):
        raise ValueError("A model-authored plan may contain only pending steps.")

    completed_ids = set(completed_step_ids)
    existing_ids = set(existing_step_ids).union(completed_ids)
    new_ids = [step.step_id for step in proposal.steps]
    if len(new_ids) != len(set(new_ids)) or existing_ids.intersection(new_ids):
        raise ValueError("Plan step IDs must be unique across the full execution history.")
    known_ids = completed_ids.union(new_ids)

    normalized_steps: list[ExecutionPlanStep] = []
    for step in proposal.steps:
        if len(step.dependencies) != len(set(step.dependencies)):
            raise ValueError("A plan step cannot list the same dependency twice.")
        if step.step_id in step.dependencies or any(dep not in known_ids for dep in step.dependencies):
            raise ValueError("A plan dependency is self-referential or missing.")
        tool = TOOL_REGISTRY.get(step.required_tool)
        if tool is None:
            raise ValueError("Plan requests a tool outside the registered local tool set.")
        schema = getattr(tool, "args_schema", None)
        validator = getattr(schema, "model_validate", None)
        if not callable(validator):
            raise ValueError("Registered tool does not expose a supported argument validator.")
        validated = validator(step.arguments)
        dumper = getattr(validated, "model_dump", None)
        if not callable(dumper):
            raise ValueError("Registered tool argument validator returned an unsupported object.")
        arguments = dumper(mode="json", exclude_none=True)
        if not isinstance(arguments, dict):
            raise ValueError("Validated tool arguments were not an object.")
        normalized_steps.append(step.model_copy(update={"arguments": arguments}))

    pending = set(new_ids)
    resolved = set(completed_ids)
    while pending:
        ready = {
            step.step_id
            for step in normalized_steps
            if step.step_id in pending and set(step.dependencies).issubset(resolved)
        }
        if not ready:
            raise ValueError("Plan dependencies contain a cycle or cannot be satisfied.")
        resolved.update(ready)
        pending.difference_update(ready)

    return proposal.model_copy(update={"steps": normalized_steps})


def completion_condition_satisfied(
    step: ExecutionPlanStep,
    observation: Mapping[str, Any],
) -> bool:
    """Evaluate the plan's machine-readable completion condition against its observation."""
    if observation.get("status") != "succeeded":
        return False
    result = observation.get("result")
    if step.completion_condition == "TOOL_SUCCEEDED":
        return True
    if step.completion_condition == "NON_EMPTY_RESULT":
        return result not in (None, "", [], {})
    if step.completion_condition == "RESULT_HAS_CITY_RECORD":
        return isinstance(result, list) and any(
            isinstance(item, Mapping) and (item.get("id") or item.get("city_id"))
            for item in result
        )
    return False
