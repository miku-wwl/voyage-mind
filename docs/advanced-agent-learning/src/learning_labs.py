"""Small, deterministic teaching implementations for agent labs A-H.

This package is intentionally independent of VoyageMind's production runtime.
Only Lab D imports OR-Tools, and it does so lazily.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol


# Lab A: the minimal state -> model -> action -> tool -> observation loop.
@dataclass
class AgentState:
    task: str
    step: int = 0
    tool_calls: int = 0
    observation: dict[str, Any] | None = None
    answer: str | None = None
    error: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Action:
    kind: str
    name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    answer: str = ""


class ModelAdapter(Protocol):
    def next_action(self, state: AgentState) -> Action: ...


class FixtureModel:
    def next_action(self, state: AgentState) -> Action:
        if state.observation is None:
            return Action("tool", "lookup", {"city": "Cedar Bay"})
        return Action("finish", answer=f"Weather is {state.observation['weather']}.")


def run_minimal_agent(
    model: ModelAdapter,
    tools: dict[str, Callable[[dict[str, Any]], dict[str, Any]]],
    *,
    max_steps: int = 4,
    max_tool_calls: int = 2,
    timeout_seconds: float = 1.0,
) -> AgentState:
    state = AgentState(task="Look up fixture weather")
    started = time.monotonic()
    while state.step < max_steps:
        if time.monotonic() - started > timeout_seconds:
            state.error = "timeout"
            break
        try:
            action = model.next_action(state)
        except Exception as exc:  # noqa: BLE001 - preserve an explicit runtime error state
            state.error = f"model_error:{type(exc).__name__}"
            break
        state.step += 1
        state.trace.append({"step": state.step, "action": action.kind, "name": action.name})
        if time.monotonic() - started > timeout_seconds:
            state.error = "timeout"
            break
        if action.kind == "finish":
            state.answer = action.answer
            break
        if action.kind != "tool":
            state.error = "invalid_action"
            break
        if action.name not in tools:
            state.error = "unknown_tool"
            break
        if state.tool_calls >= max_tool_calls:
            state.error = "tool_limit"
            break
        state.tool_calls += 1
        try:
            state.observation = tools[action.name](action.arguments)
        except Exception as exc:  # noqa: BLE001 - tool failures become bounded observations
            state.error = f"tool_error:{type(exc).__name__}"
            break
        state.trace.append({"step": state.step, "observation": state.observation})
        if time.monotonic() - started > timeout_seconds:
            state.error = "timeout"
            break
    if state.error is None and state.answer is None and state.step >= max_steps:
        state.error = "step_limit"
    return state


def lab_a() -> dict[str, Any]:
    tools = {"lookup": lambda args: {"weather": "sunny", "city": args["city"]}}
    done = run_minimal_agent(FixtureModel(), tools)
    unknown = run_minimal_agent(
        type("UnknownToolModel", (), {"next_action": lambda self, state: Action("tool", "admin_delete")})(), tools
    )
    timeout = run_minimal_agent(
        type("SlowModel", (), {"next_action": lambda self, state: (time.sleep(0.01), Action("finish", answer="late"))[1]})(),
        tools,
        timeout_seconds=0.001,
    )
    tool_limited = run_minimal_agent(FixtureModel(), tools, max_tool_calls=0)
    step_limited = run_minimal_agent(FixtureModel(), tools, max_steps=1)
    return {"success": done.answer, "steps": done.step, "tool_calls": done.tool_calls,
            "unknown_tool_error": unknown.error, "timeout_error": timeout.error,
            "tool_limit_error": tool_limited.error, "step_limit_error": step_limited.error,
            "state_trace": done.trace,
            "timeout_semantics": "cooperative boundary; synchronous fixture call is detected after it returns"}


# Lab B: deliberately small JSON Schema subset: object/required/properties/type/enum.
@dataclass(frozen=True)
class ToolSpec:
    name: str
    schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]


class ToolRegistry:
    def __init__(self, max_output_bytes: int = 512) -> None:
        self.tools: dict[str, ToolSpec] = {}
        self.max_output_bytes = max_output_bytes

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self.tools:
            raise ValueError("duplicate_tool")
        self.tools[spec.name] = spec

    @staticmethod
    def validate(arguments: Any, schema: dict[str, Any]) -> str | None:
        if not isinstance(arguments, dict) or schema.get("type") != "object":
            return "expected_object"
        for name in schema.get("required", []):
            if name not in arguments:
                return f"missing:{name}"
        for name, value in arguments.items():
            prop = schema.get("properties", {}).get(name)
            if prop is None:
                return f"unknown_argument:{name}"
            expected = prop.get("type")
            matches = {"string": lambda x: isinstance(x, str),
                       "integer": lambda x: isinstance(x, int) and not isinstance(x, bool),
                       "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
                       "boolean": lambda x: isinstance(x, bool)}.get(expected, lambda x: False)(value)
            if not matches:
                return f"invalid_type:{name}"
            if "enum" in prop and value not in prop["enum"]:
                return f"invalid_enum:{name}"
        return None

    def invoke(self, name: str, arguments: Any) -> dict[str, Any]:
        spec = self.tools.get(name)
        if spec is None:
            return {"ok": False, "error": "unknown_tool"}
        problem = self.validate(arguments, spec.schema)
        if problem:
            return {"ok": False, "error": problem}
        try:
            value = spec.handler(arguments)
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) > self.max_output_bytes:
                return {"ok": False, "error": "output_too_large"}
            return {"ok": True, "result": json.loads(encoded)}
        except Exception as exc:  # noqa: BLE001 - serialize handler failures at the tool boundary
            return {"ok": False, "error": f"tool_error:{type(exc).__name__}"}


def parse_structured_output(raw: str, *, max_bytes: int = 256) -> dict[str, Any]:
    if len(raw.encode("utf-8")) > max_bytes:
        return {"ok": False, "error": "output_too_large"}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_json"}
    if not isinstance(value, dict):
        return {"ok": False, "error": "expected_object"}
    return {"ok": True, "value": value}


def lab_b() -> dict[str, Any]:
    registry = ToolRegistry(max_output_bytes=64)
    registry.register(ToolSpec("weather", {"type": "object", "required": ["city"],
                                            "properties": {"city": {"type": "string", "enum": ["Cedar Bay"]}}},
                               lambda args: {"city": args["city"], "weather": "sunny"}))
    registry.register(ToolSpec("large", {"type": "object", "properties": {}}, lambda _args: {"x": "a" * 100}))
    return {
        "valid": registry.invoke("weather", {"city": "Cedar Bay"}),
        "missing": registry.invoke("weather", {}),
        "wrong_type": registry.invoke("weather", {"city": 4}),
        "not_allowed_enum": registry.invoke("weather", {"city": "Other"}),
        "unknown_tool": registry.invoke("admin_delete", {}),
        "large_result": registry.invoke("large", {}),
        "invalid_json": parse_structured_output("{not-json}"),
        "oversize_output": parse_structured_output('{"x":"' + ("x" * 300) + '"}')}


# Lab C: same fixture facts with two genuinely different control flows.
def run_react(*, observed_weather: str = "rain") -> dict[str, Any]:
    state = {"weather": None, "route": None}
    calls: list[str] = []
    for _ in range(4):
        if state["weather"] is None:
            calls.append("weather")
            state["weather"] = observed_weather
        elif state["route"] is None:
            route = "route_rain_safe" if state["weather"] == "rain" else "route_short"
            calls.append(route)
            state["route"] = "coastal-safe" if state["weather"] == "rain" else "short"
        else:
            break
    return {"calls": calls, "state": state, "steps": len(calls),
            "failure_recovery": "route chosen after observing the current weather"}


def run_plan_execute(*, route_tool_fails: bool = False) -> dict[str, Any]:
    plan = ["weather", "route_rain_safe"]
    calls: list[str] = []
    state = {"weather": None, "route": None}
    for step in plan:
        calls.append(step)
        if step == "weather":
            state["weather"] = "rain"
        elif route_tool_fails:
            state["route"] = "failed"
            break
        elif state["weather"] == "rain":
            state["route"] = "coastal-safe"
    return {"plan": plan, "calls": calls, "state": state, "steps": len(calls),
            "failure_recovery": "stopped with explicit route failure" if route_tool_fails else "executed precomputed dependent step"}


def lab_c() -> dict[str, Any]:
    return {"react": run_react(), "react_weather_changed": run_react(observed_weather="sunny"),
            "plan_execute": run_plan_execute(),
            "plan_failure": run_plan_execute(route_tool_fails=True),
            "control_flow_note": "both use the same deterministic fixture; the observed difference is orchestration, not model intelligence"}


# Lab D: deterministic validator first, then a real OR-Tools CP-SAT model.
TRAVEL_ITEMS = {
    "Cedar Garden": {"cost": 35, "drive": 100, "value": 10},
    "Harbor Walk": {"cost": 50, "drive": 80, "value": 8},
    "Old Museum": {"cost": 20, "drive": 30, "value": 5},
}


def validate_trip(selected: list[str], *, budget: int = 80, drive_limit: int = 180,
                  must_visit: set[str] | None = None, excluded: set[str] | None = None) -> list[str]:
    must_visit = must_visit or {"Harbor Walk"}
    excluded = excluded or {"Old Museum"}
    errors: list[str] = []
    unknown = sorted(set(selected) - set(TRAVEL_ITEMS))
    if unknown:
        errors.append("unknown_place")
    valid = [TRAVEL_ITEMS[name] for name in selected if name in TRAVEL_ITEMS]
    if sum(item["cost"] for item in valid) > budget:
        errors.append("budget_exceeded")
    if sum(item["drive"] for item in valid) > drive_limit:
        errors.append("driving_limit_exceeded")
    if not must_visit.issubset(set(selected)):
        errors.append("must_visit_missing")
    if excluded.intersection(selected):
        errors.append("excluded_place_selected")
    return errors


def solve_trip() -> dict[str, Any]:
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    places = list(TRAVEL_ITEMS)
    take = {name: model.new_bool_var(f"take_{index}") for index, name in enumerate(places)}
    model.add(sum(TRAVEL_ITEMS[name]["cost"] * take[name] for name in places) <= 80)
    model.add(sum(TRAVEL_ITEMS[name]["drive"] * take[name] for name in places) <= 180)
    model.add(take["Harbor Walk"] == 1)
    model.add(take["Old Museum"] == 0)
    model.maximize(sum(TRAVEL_ITEMS[name]["value"] * take[name] for name in places))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 41
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"status": solver.status_name(status), "selected": [], "objective": None, "validator_errors": []}
    selected = [name for name in places if solver.value(take[name])]
    return {"status": solver.status_name(status), "selected": selected,
            "objective": solver.objective_value, "validator_errors": validate_trip(selected),
            "scope_limit": "only encoded fixture constraints are represented"}


def lab_d() -> dict[str, Any]:
    direct = ["Cedar Garden", "Harbor Walk", "Old Museum"]
    return {"direct_candidate": direct, "direct_violations": validate_trip(direct),
            "solver": solve_trip(), "infeasible_fixture": solve_trip_for_infeasible_case(),
            "interpretation": "solver optimality is conditional on the encoded data and constraints"}


def solve_trip_for_infeasible_case() -> dict[str, Any]:
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    harbor = model.new_bool_var("harbor")
    model.add(harbor == 1)
    model.add(50 * harbor <= 40)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    status = solver.solve(model)
    return {"status": solver.status_name(status), "correctly_infeasible": status == cp_model.INFEASIBLE}


# Lab E: explicitly seeded errors, with bounded and distinguishable repair modes.
def repair_trip(candidate: list[str], mode: str) -> dict[str, Any]:
    errors = validate_trip(candidate)
    revision_steps: list[dict[str, Any]] = []
    if mode == "none" or not errors:
        revised = list(candidate)
    elif mode == "deterministic":
        revised = [name for name in candidate if name != "Old Museum"]
        if "Harbor Walk" not in revised:
            revised.append("Harbor Walk")
        while validate_trip(revised) and "Cedar Garden" in revised:
            revised.remove("Cedar Garden")
        revision_steps.append({"method": "fixed_order_rule", "remaining_errors": validate_trip(revised)})
    elif mode == "fixture_agent":
        feedback = ";".join(errors)
        revised = [name for name in candidate if name != "Old Museum"]
        revision_steps.append({"feedback": errors, "change": "remove excluded place"})
        if "Harbor Walk" not in revised and "must_visit_missing" in feedback:
            revised.append("Harbor Walk")
        if "budget_exceeded" in feedback and "Cedar Garden" in revised:
            revised.remove("Cedar Garden")
            revision_steps.append({"feedback": ["budget_exceeded"], "change": "drop optional garden"})
    else:
        raise ValueError("unknown_repair_mode")
    return {"initial_errors": errors, "revised": revised, "final_errors": validate_trip(revised),
            "revision_steps": revision_steps}


def lab_e() -> dict[str, Any]:
    seeded = ["Cedar Garden", "Harbor Walk", "Old Museum"]
    return {mode: repair_trip(seeded, mode) for mode in ("none", "deterministic", "fixture_agent")} | {
        "seed_note": "Old Museum and over-budget selection were deliberately injected; this is not a natural-error rate study"}


# Lab F: the vectors below are hand-authored numeric teaching features, not embeddings.
MEMORIES = [
    {"id": "m1", "text": "avoid overnight driving", "terms": {"avoid", "overnight", "driving"},
     "vector": [1.0, 0.0, 0.0], "constraints": ["no_overnight_driving"], "expires": 9999999999},
    {"id": "m2", "text": "prefers coastal walks", "terms": {"prefers", "coastal", "walks"},
     "vector": [0.0, 1.0, 0.0], "constraints": ["coast"], "expires": 9999999999},
    {"id": "m3", "text": "old budget preference", "terms": {"old", "budget"},
     "vector": [0.0, 0.0, 1.0], "constraints": ["budget_40"], "expires": 0},
]


def cosine(left: list[float], right: list[float]) -> float:
    denominator = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
    return sum(x * y for x, y in zip(left, right)) / denominator if denominator else 0.0


def retrieve_memory(query: str, query_vector: list[float], *, now: int, limit: int = 2) -> list[dict[str, Any]]:
    words = set(re.findall(r"[a-z]+", query.lower()))
    scored = []
    for item in MEMORIES:
        if item["expires"] < now:
            continue
        lexical = len(words & item["terms"])
        vector = cosine(query_vector, item["vector"])
        score = lexical * 2.0 + vector
        if score > 0:
            scored.append((score, item))
    return [item for _score, item in sorted(scored, key=lambda pair: (-pair[0], pair[1]["id"]))[:limit]]


def lab_f() -> dict[str, Any]:
    cases = {
        "keyword": ("avoid overnight driving", [1.0, 0.0, 0.0]),
        "synonym_vector_only": ("keep the trip safe at night", [0.9, 0.0, 0.1]),
        "no_clue": ("plan something nice", [0.0, 0.0, 0.0]),
        "expired": ("old budget preference", [0.0, 0.0, 1.0]),
    }
    found = {name: [item["id"] for item in retrieve_memory(query, vector, now=10)]
             for name, (query, vector) in cases.items()}
    current_request = {"budget": 100, "source": "current_request"}
    recalled = {"budget": 40, "source": "memory"}
    resolved = current_request if current_request["source"] == "current_request" else recalled
    return {"retrieval": found, "query_case_recall": {name: bool(ids) for name, ids in found.items()},
            "constraint_preservation": {"current_budget": resolved["budget"], "winner": resolved["source"]},
            "vector_provenance": "hand-authored numeric features, not model embeddings"}


# Lab G: tiny role registry, shared budget and deterministic aggregation.
class SharedBudget:
    def __init__(self, amount: float) -> None:
        self.amount = amount
        self.spent = 0.0
        self.lock = threading.Lock()

    def reserve(self, cost: float) -> bool:
        with self.lock:
            if self.spent + cost > self.amount:
                return False
            self.spent += cost
            return True


def worker(name: str, budget: SharedBudget, result: str, *, fail: bool = False, cost: float = 0.02) -> dict[str, Any]:
    if fail:
        return {"role": name, "ok": False, "error": "fixture_failure"}
    if not budget.reserve(cost):
        return {"role": name, "ok": False, "error": "budget_exhausted"}
    return {"role": name, "ok": True, "result": result, "cost": cost}


def lab_g() -> dict[str, Any]:
    role_registry = {
        "route": lambda budget: worker("route", budget, "coastal"),
        "weather": lambda budget: worker("weather", budget, "rain"),
        "lodging": lambda budget: worker("lodging", budget, "inn"),
    }
    roles = ("route", "weather", "lodging")
    sequential_budget = SharedBudget(0.05)
    sequential = [role_registry[role](sequential_budget) for role in roles]
    parallel_budget = SharedBudget(0.06)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(role_registry[role], parallel_budget) for role in roles]
        parallel = sorted((future.result() for future in futures), key=lambda row: row["role"])
    supervisor_budget = SharedBudget(0.03)
    supervisor = [role_registry[role](supervisor_budget) for role in roles]
    failure = worker("route", SharedBudget(0.05), "coastal", fail=True)
    conflicting = ["coastal", "inland"]
    return {"role_registry": list(role_registry), "sequential": sequential,
            "parallel": parallel, "supervisor_shared_budget": supervisor,
            "sequential_spent": sequential_budget.spent, "parallel_spent": parallel_budget.spent,
            "supervisor_spent": supervisor_budget.spent, "worker_failure": failure,
            "conflict_detected": len(set(conflicting)) > 1,
            "timing_note": "worker scheduling is demonstrated; wall-clock speed is not a claim from this tiny fixture"}


# Lab H: a hard constraint gate dominates cost savings.
def calculate_reward(*, success: bool, violations: int, correct_infeasible: bool,
                     unknown_preserved: bool, cost: float, tool_calls: int) -> float:
    if violations:
        return -1.0 - 0.1 * violations
    return (0.5 * float(success) + 0.2 * float(correct_infeasible)
            + 0.2 * float(unknown_preserved) - 0.1 * cost - 0.02 * tool_calls)


def lab_h() -> dict[str, Any]:
    valid = calculate_reward(success=True, violations=0, correct_infeasible=False,
                             unknown_preserved=True, cost=0.2, tool_calls=2)
    hacked = calculate_reward(success=False, violations=1, correct_infeasible=False,
                              unknown_preserved=False, cost=0.0, tool_calls=0)
    cost_only_valid = -0.1 * 0.2 - 0.02 * 2
    cost_only_violation = 0.0  # a naive cost-only reward would prefer the invalid no-tool answer
    return {"valid_reward": valid, "hard_violation_reward": hacked,
            "naive_cost_only_valid": cost_only_valid,
            "naive_cost_only_violation": cost_only_violation,
            "correct_infeasible_example": calculate_reward(success=False, violations=0,
                                                             correct_infeasible=True,
                                                             unknown_preserved=True, cost=0.1,
                                                             tool_calls=1),
            "unknown_not_claimed_as_success": "unknown preservation is measured explicitly"}


def run_labs_a_to_h() -> dict[str, Any]:
    return {"lab_a_runtime": lab_a(), "lab_b_tool_calling": lab_b(),
            "lab_c_control_flow": lab_c(), "lab_d_solver": lab_d(),
            "lab_e_reflection": lab_e(), "lab_f_memory": lab_f(),
            "lab_g_multi_agent": lab_g(), "lab_h_reward": lab_h()}
