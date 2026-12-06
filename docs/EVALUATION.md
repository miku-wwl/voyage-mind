# Evaluation design

The versioned dataset `nz-reference-v1` contains 30 project-authored New Zealand scenarios across eight categories:

| Category | Cases |
| --- | ---: |
| Basic planning | 4 |
| Budget constraints | 4 |
| Time and route constraints | 4 |
| Preference aware | 4 |
| Multi-city | 4 |
| Infeasible requests | 3 |
| Dynamic replanning | 4 |
| Tool failure recovery | 3 |

Each case includes a request, initial environment/preferences, expected outcome type, hard/soft constraint metadata, allowed tools, and validation expectations. Dynamic scenarios compare an initial request with its changed request. Recovery scenarios declare a bounded one-shot tool failure injection. The dataset is project-authored research material, not an external travel benchmark and not a sample of real trips.

## Strategies

- `DETERMINISTIC_OR_TOOLS_BASELINE` runs the same solver and independent validation without an agent model.
- `LANGGRAPH_FIXTURE_AGENT` invokes the real LangGraph graph, deterministic fixture model, registered tools, OR-Tools solver, and validator. Its short-lived checkpoints use `MemorySaver`; production trips use PostgreSQL checkpoints.

Every result stores the dataset file SHA-256, strategy/provider labels, solver configuration, scenario results, and a summary in PostgreSQL. Token use is unavailable in these modes; fixture cost is not reported as an API charge. No live LLM is used in the evaluation.

## Metrics

- `task_success_rate`: fraction where the produced feasibility outcome matches the scenario's expected feasible/infeasible outcome.
- `normal_task_success_rate`: successful outcomes among scenarios expected to be feasible.
- `infeasible_detection_rate`: correctly rejected outcomes among scenarios expected to be infeasible.
- `hard_constraint_satisfaction_rate`: no modeled validation failure on a produced itinerary; an infeasible result counts as no itinerary being returned.
- Budget, driving-time, route, exclusion, and preference metrics are computed where the corresponding scenario/check applies; unavailable preference cases are omitted from that rate.
- `replanning_success_rate`: final changed-request outcome matches expectation for the dynamic-replanning category; initial feasibility is stored separately.
- `tool_recovery_rate`: among three injected-failure cases, the designated tool has both a failed attempt and a later successful attempt. The solver baseline reports this as not measured.
- Mean tool calls and wall latency describe only the local fixture/solver run and should not be generalized to an LLM or real travel service.

These are software behavior checks against the project's own finite fixtures. They do not establish travel accuracy, user satisfaction, generalization to other countries, or LLM quality. Walking-distance and arbitrary free-text requirements are not currently evaluated; the frontend captures them, but they are outside the v0.1 solver model.
