# AI Agent Engineering Masterclass — Source Code Atlas

**Code baseline:** VoyageMind v2.0.0, commit 78c1bb2f0093e4fb74411adb1cee2bfa43552d10.<br>
Line references identify this pinned source snapshot. Open the named symbol and follow imports rather than treating a range as a public API.

## Read the system by execution path

| Layer | Source and symbols | Responsibility | Does not own |
|---|---|---|---|
| ASGI lifecycle | backend/app/main.py:27-54 — lifespan, app and router registration | FastAPI setup, startup/shutdown and API mounts | Agent decisions |
| Request/domain contract | backend/app/api/schemas.py; backend/app/domain/schemas.py | Boundary and domain validation | Solver correctness |
| HTTP routes | backend/app/api/router.py:286-365 — create_trip, plan_trip, replan_trip | Persist request and enqueue a run | Model/tool execution |
| Run service | backend/app/api/services.py:60-105,276-483 — append_event, observation persistence, run_agent_task | Orchestration, status/events and finalization | Provider protocol |
| Agent state | backend/app/agent/state.py:8-31 — AgentState | Typed graph state and message reducer | Product database schema |
| Graph runtime | backend/app/agent/runtime.py:48-559 — build_graph; run_graph begins at 562 | Bounded nodes, transitions and checkpoint integration | Hard-constraint authority |
| Strategy metadata | backend/app/agent/strategies.py:12 onward — StrategySpec, strategy_catalog | Strategy capabilities and availability | Itinerary optimization |
| Provider/accounting | backend/app/agent/provider.py; budget.py:96 onward,328 onward,572 onward,620 onward; usage_ledger.py:28 onward | Provider calls, reservations, settlement and evidence | Inference quality |
| Tool contracts | backend/app/tools/registry.py:12-78; tools/providers.py; tools/simulated_environment.py | Typed arguments and evidence-producing functions | Booking or inventory guarantees |
| Planning | backend/app/planning/optimizer.py:191-669,674 onward; planning/assessment.py | Candidate-constrained optimization and independent checks | Semantic truth of user intent |
| Live evidence | backend/app/planning/live_observations.py:28 onward,80 onward,213 onward | Freshness, provenance and solver-input mapping | Provider availability guarantee |
| Multi-agent graphs | backend/app/agent/multi_agent.py:236-387,1074-1387 | Shared budgets, workers, dispatch, merge and validation | Automatic quality improvement |
| Memory/context | backend/app/memory/context.py:157 onward,313 onward; embeddings.py:19-42 | Retrieval ranking and bounded context preview | Model training |
| Evaluation | backend/app/evaluation/planning_strategies.py:183-310; trajectory.py:20 onward; api/services.py:483 onward | Independent proposal checks, trajectories and evaluation | Out-of-sample guarantee |
| Learning | backend/app/learning/contextual_bandit.py:17-90; policy.py:16 onward; agent_lightning.py:8 onward | CPU policy math and native rollout handoff | LLM weight training |
| Persistence | backend/app/persistence/db.py:19 onward; persistence/models.py | SQLAlchemy/PostgreSQL session and records | Graph control flow |
| Frontend | frontend/src/features/voyage/api.ts; routes/_authenticated/new-trip.tsx, trips/$tripId.tsx, agent-activity.tsx; features/voyage/itinerary-map.tsx | User workflow, event display, map and research views | Backend validation |
| Build/CI | Dockerfiles, Compose files and .github/workflows | Packaging and required checks | Runtime semantics |

## Chain A — Create a trip and save a checked itinerary

~~~~text
Browser form
  → frontend/src/routes/_authenticated/new-trip.tsx
  → frontend/src/features/voyage/api.ts
  → POST /api/trips (router.create_trip, router.py:286)
  → TripCreate and TripRequest validation
  → Trip row + initial revision
  → POST /api/trips/{id}/plan (router.py:352)
  → run record/background task
  → run_agent_task (services.py:276)
  → build_graph (runtime.py:48)
  → select_tools ↔ execute_tools
  → draft_candidate → optimize → validate
  → durable trip, run and revision state
  → GET /api/runs/{id}/events (SSE, router.py:470)
  → frontend/src/routes/_authenticated/agent-activity.tsx and trip page
~~~~

The route handler is not the agent: trip creation stores the request, then planning creates a separate run. The graph returns candidate and validation state; the service translates it into durable run/trip records. This separation supports retries, background execution and evidence inspection.

## Chain B — Provider request and durable budget accounting

~~~~text
Provider node / structured planning call
  → live_model(settings) checks provider, prices and positive caps
  → reserve_model_call(...) creates an attempt and reserves estimated cost
  → provider invocation with configured timeout/retry policy
  → token usage and provider response IDs extracted
  → settle_model_call(...) records known usage and adjusts reservation
  → response evidence sanitized, hashed and persisted
~~~~

Read provider.py from live_model onward, then budget.py:96 onward, 328 onward, 572 onward, 620 onward and usage_ledger.py:28 onward. Reservation is an upper-bound guard before the network request. Settlement uses provider-reported token usage when available. If the process cannot establish whether a request was charged, accounting can mark it unknown; unknown is not zero. A hash-linked ledger supports tamper evidence but is not a provider invoice.

## Chain C — Memory, context and multi-agent execution

~~~~text
Current request (explicit hard constraints take precedence)
  → retrieve_memories(query, request, strategy)
  → bounded preview preserving permissions, provenance and task state
  → selected specialist graph
  → shared execution budget and role-scoped worker context
  → worker evidence → aggregation → deterministic optimizer → validator
~~~~

memory/context.py ranks records and builds preview payloads; it does not mutate model weights. multi_agent.py constructs sequential, supervisor and parallel graphs with shared call/tool limits. Workers return scoped evidence. The independent optimizer and validator stay downstream. More agents add coordination cost and failure modes; they do not remove the constraint boundary.

## Chain D — Dataset to policy update

~~~~text
Registered dataset and protocol
  → selected split and strategy execution
  → independent task/constraint evaluation
  → trajectory and reward record
  → CPU policy update (only when the runner authorizes the training split)
  → frozen evaluation split
~~~~

gate_e_protocols.py verifies protocol/dataset hashes and split rules. planning_strategies.py computes strategy-specific checks; trajectory.py extracts minimized observations and outcomes. contextual_bandit.py implements LinUCB scoring and updates. agent_lightning.py prepares a handoff object; it is not a trained checkpoint. In the recorded native rollout, training eligibility was false and optimizer steps and weight updates were zero.

## First reading sequence

1. backend/app/agent/state.py, then runtime.py:48-559.
2. provider.py and budget.py before enabling a live provider.
3. planning/optimizer.py:191 onward and its tests before changing constraints.
4. api/services.py:276-483 with api/router.py:286 onward for persistence and event flow.
5. memory/context.py and agent/multi_agent.py for context and coordination.
6. evaluation/gate_e_protocols.py, planning_strategies.py and trajectory.py before interpreting research scores.
7. Useful existing tests include test_agent_runtime.py, test_model_budget.py, test_optimizer.py, test_memory_context.py, test_multi_agent.py and evaluation protocol tests.

Use rg -n "def symbol" backend/app to refresh locations when studying another commit.
