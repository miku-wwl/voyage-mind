from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.config.settings import LIVE_MODEL_PROVIDERS, Settings, live_provider_configuration_blockers

StrategyImplementation = Literal["IMPLEMENTED", "DESIGN_ONLY"]


@dataclass(frozen=True)
class StrategySpec:
    id: str
    label: str
    implementation: StrategyImplementation
    requires_model: bool
    uses_tools: bool
    uses_solver: bool
    execution_note: str


STRATEGY_REGISTRY: tuple[StrategySpec, ...] = (
    StrategySpec(
        id="DETERMINISTIC_SOLVER",
        label="Deterministic OR-Tools solver",
        implementation="IMPLEMENTED",
        requires_model=False,
        uses_tools=False,
        uses_solver=True,
        execution_note="Structured request, simulated reference candidates, CP-SAT, independent validation.",
    ),
    StrategySpec(
        id="LLM_DIRECT",
        label="Direct structured LLM plan",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=False,
        uses_solver=False,
        execution_note="A metered structured-plan adapter returns raw, un-repaired itinerary proposals for independent validation.",
    ),
    StrategySpec(
        id="LLM_TOOL_CALLING_NO_SOLVER",
        label="Tool calling without solver",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=False,
        execution_note="Bounded local tool calls feed an un-repaired structured itinerary proposal; no solver is invoked.",
    ),
    StrategySpec(
        id="LLM_TOOL_CALLING",
        label="Tool-calling agent",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note=(
            "Gate A uses the shared tool-and-solver runtime; this catalog entry is not an independent "
            "comparison arm. A no-solver tool-calling ablation requires a separate implementation."
        ),
    ),
    StrategySpec(
        id="REACT",
        label="ReAct action-observation loop",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note=(
            "The shared graph and Gate C pilot runner provide bounded incremental action-observation turns without "
            "storing hidden chain-of-thought; live comparative results remain separately recorded."
        ),
    ),
    StrategySpec(
        id="PLAN_AND_EXECUTE",
        label="Plan and execute",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=False,
        execution_note=(
            "A structured, dependency-checked tool plan is generated before execution; actual observations update "
            "step status and permit one bounded remaining-plan revision."
        ),
    ),
    StrategySpec(
        id="REFLECTION",
        label="Validator-guided reflection",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=False,
        uses_solver=False,
        execution_note=(
            "A request can enable one or two bounded revision rounds. Each failed candidate is preserved with "
            "independent validator feedback; revised reference-city IDs are schema-checked, re-solved, and revalidated. "
            "Fixture mode exercises the same control flow without claiming model reasoning."
        ),
    ),
    StrategySpec(
        id="HYBRID_LLM_OR_TOOLS",
        label="Hybrid LLM and OR-Tools",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note="The model gathers and selects candidates; OR-Tools enforces modeled constraints; a separate validator checks the result.",
    ),
)


def strategy_catalog(settings: Settings) -> list[dict[str, object]]:
    live_ready = (
        settings.model_provider in LIVE_MODEL_PROVIDERS
        and not live_provider_configuration_blockers(settings)
    )
    catalog: list[dict[str, object]] = []
    for spec in STRATEGY_REGISTRY:
        if spec.implementation == "DESIGN_ONLY":
            readiness = "NOT_IMPLEMENTED"
        elif not spec.requires_model:
            readiness = "READY_OFFLINE"
        elif settings.model_provider == "FIXTURE_MODEL":
            readiness = "READY_WITH_FIXTURE"
        else:
            readiness = "READY_LIVE_CONFIGURATION" if live_ready else "BLOCKED_LIVE_CONFIGURATION"
        catalog.append(
            {
                "id": spec.id,
                "label": spec.label,
                "implementation": spec.implementation,
                "requires_model": spec.requires_model,
                "uses_tools": spec.uses_tools,
                "uses_solver": spec.uses_solver,
                "readiness": readiness,
                "execution_note": spec.execution_note,
                "live_model_validation": "NOT_TESTED",
            }
        )
    return catalog
