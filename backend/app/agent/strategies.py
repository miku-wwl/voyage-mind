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
        uses_solver=True,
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
    StrategySpec(
        id="SINGLE_AGENT_LANGGRAPH",
        label="Single-agent LangGraph",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note="Product trip runs route through the LangGraph agent, registered tools, OR-Tools, and independent validation.",
    ),
    StrategySpec(
        id="MULTI_AGENT_SEQUENTIAL_SPECIALISTS",
        label="Multi-agent sequential specialists",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note="Product trip runs use sequential research workers followed by the shared OR-Tools optimizer and independent validator.",
    ),
    StrategySpec(
        id="MULTI_AGENT_SUPERVISOR_WORKERS",
        label="Multi-agent supervisor and workers",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note="Product trip runs use bounded supervisor dispatch and worker evidence, followed by the shared OR-Tools optimizer and independent validator.",
    ),
    StrategySpec(
        id="MULTI_AGENT_PARALLEL_RESEARCH",
        label="Multi-agent parallel research",
        implementation="IMPLEMENTED",
        requires_model=True,
        uses_tools=True,
        uses_solver=True,
        execution_note="Product trip runs use parallel research workers followed by the shared OR-Tools optimizer and independent validator.",
    ),
)

STRATEGY_METADATA: dict[str, dict[str, object]] = {
    "DETERMINISTIC_SOLVER": {
        "catalog_scope": "EVALUATION_BASELINE",
        "product_selectable": False,
        "runtime_entrypoint": "app.planning.optimizer.optimize_itinerary",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_PROSPECTIVE_GENERATED_V1_1_24_OF_24_STATIC_SYNTHETIC",
        "live_model_validation": "NOT_APPLICABLE_NO_MODEL",
    },
    "LLM_DIRECT": {
        "catalog_scope": "RESEARCH_COMPARATOR",
        "product_selectable": False,
        "runtime_entrypoint": "archive:v2.2.0/backend/scripts/run_live_planning_comparison.py#_execute_arm:LLM_DIRECT",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_STRUCTURED_PROPOSAL_EVALUATOR",
        "live_model_validation": "LIMITED_LIVE_GATE_B_PILOT",
    },
    "LLM_TOOL_CALLING_NO_SOLVER": {
        "catalog_scope": "RESEARCH_ABLATION",
        "product_selectable": False,
        "runtime_entrypoint": "archive:v2.2.0/backend/scripts/run_live_planning_comparison.py#_execute_arm:LLM_TOOL_CALLING_NO_SOLVER",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_TOOL_OBSERVATION_AND_PROPOSAL_EVALUATOR",
        "live_model_validation": "LIMITED_LIVE_GATE_B_PILOT",
    },
    "LLM_TOOL_CALLING": {
        "catalog_scope": "PRODUCT_RUNTIME_COMPONENT",
        "product_selectable": False,
        "runtime_entrypoint": "api.services.run_agent_task->agent.runtime.run_graph",
        "exposed_as": "SINGLE_AGENT_LANGGRAPH",
        "reflection_support": True,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_FIXTURE_RUNTIME_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_A_V2_PILOT",
    },
    "REACT": {
        "catalog_scope": "RESEARCH_COMPARATOR",
        "product_selectable": False,
        "runtime_entrypoint": "archive:v2.2.0/backend/scripts/run_gate_c_planning_comparison.py#_run_react",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_BOUNDED_TOOL_LOOP_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_C_V2_PILOT",
    },
    "PLAN_AND_EXECUTE": {
        "catalog_scope": "RESEARCH_COMPARATOR",
        "product_selectable": False,
        "runtime_entrypoint": "archive:v2.2.0/backend/scripts/run_gate_c_planning_comparison.py#_run_plan_execute",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_DEPENDENCY_AND_COMPLETION_CONDITION_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_C_V2_PILOT",
    },
    "REFLECTION": {
        "catalog_scope": "PRODUCT_FEATURE_ON_SINGLE_AGENT",
        "product_selectable": False,
        "runtime_entrypoint": "agent.runtime.replan->optimize->validate (reflection_rounds)",
        "exposed_as": "SINGLE_AGENT_LANGGRAPH.reflection_rounds",
        "reflection_support": True,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_TARGETED_REFLECTION_RUNTIME_TESTS",
        "live_model_validation": "SEEDED_REPAIR_PILOT; NATURAL_STUDY_OBSERVED_ZERO_ERRORS",
    },
    "HYBRID_LLM_OR_TOOLS": {
        "catalog_scope": "RESEARCH_COMPARATOR",
        "product_selectable": False,
        "runtime_entrypoint": "archive:v2.2.0/backend/scripts/run_live_planning_comparison.py#_execute_arm:HYBRID_LLM_OR_TOOLS",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_OR_TOOLS_AND_INDEPENDENT_VALIDATOR",
        "live_model_validation": "LIMITED_LIVE_GATE_B_PILOT",
    },
    "SINGLE_AGENT_LANGGRAPH": {
        "catalog_scope": "PRODUCT_REQUEST_MODE",
        "product_selectable": True,
        "runtime_entrypoint": "api.services.run_agent_task->agent.runtime.run_graph",
        "reflection_support": True,
        "memory_support": False,
        "multi_agent_support": False,
        "offline_validation": "PASS_FIXTURE_AND_POSTGRES_RUNTIME_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_A_PILOT_AND_ONE_AGL_ROLLOUT",
    },
    "MULTI_AGENT_SEQUENTIAL_SPECIALISTS": {
        "catalog_scope": "PRODUCT_REQUEST_MODE",
        "product_selectable": True,
        "runtime_entrypoint": "api.services.run_agent_task->run_multi_agent_pattern:SEQUENTIAL_SPECIALISTS",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": True,
        "offline_validation": "PASS_MULTI_AGENT_FIXTURE_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_E_V9_V11_SIX_RUNS",
    },
    "MULTI_AGENT_SUPERVISOR_WORKERS": {
        "catalog_scope": "PRODUCT_REQUEST_MODE",
        "product_selectable": True,
        "runtime_entrypoint": "api.services.run_agent_task->run_multi_agent_pattern:SUPERVISOR_WORKERS",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": True,
        "offline_validation": "PASS_SCHEMA_DISPATCH_FAILURE_AND_FIXTURE_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_E_V9_V11_SIX_RUNS; HISTORICAL_V5_PARTIAL",
    },
    "MULTI_AGENT_PARALLEL_RESEARCH": {
        "catalog_scope": "PRODUCT_REQUEST_MODE",
        "product_selectable": True,
        "runtime_entrypoint": "api.services.run_agent_task->run_multi_agent_pattern:PARALLEL_RESEARCH_WORKERS",
        "reflection_support": False,
        "memory_support": False,
        "multi_agent_support": True,
        "offline_validation": "PASS_PARALLEL_WORKER_AND_FAILURE_TESTS",
        "live_model_validation": "LIMITED_LIVE_GATE_E_V9_V11_SIX_RUNS",
    },
}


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
                **STRATEGY_METADATA[spec.id],
            }
        )
    return catalog
