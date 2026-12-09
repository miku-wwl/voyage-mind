# VoyageMind AI Agent Engineering — 16 Zero-Cost Labs

**Pinned source:** v2.0.0 / 78c1bb2f0093e4fb74411adb1cee2bfa43552d10<br>
**Budget:** no model/API calls; do not enable LIVE_MODEL, DeepSeek, Bedrock, or a remote optimizer.

Execution classes:
- **FRESH_OFFLINE_TEST** — local test/runner executed now; no paid model/network is intended.
- **OFFLINE_REPLAY** — saved evidence is re-read and evaluated locally.
- **RECORDED_LIVE_EVIDENCE** — historical live record; do not call the provider again.
- **PRIOR_INTEGRATION_EVIDENCE** — reuse earlier browser/PostgreSQL acceptance; not a new run.

## Safe setup

Use a dedicated v2.0.0 checkout and backend/.venv. Confirm backend/tests/conftest.py selects an isolated test configuration. Never point a lab at the user’s production DB, use credentials in command lines, or run a provider-backed test. Product defaults use Fixture and zero model budget.

## Lab 01 — Run Fixture Mode

- **Class:** PRIOR_INTEGRATION_EVIDENCE; the stable release acceptance already verified the fixture deployment and Chromium journey.
- **Read:** docs/FINAL_DELIVERY.md, docker-compose.yml, backend/app/config/settings.py.
- **Command if a fresh UI session is needed:**
~~~~powershell
docker compose up -d --build
~~~~
Open http://127.0.0.1:4173, create a trip, choose Fixture, inspect itinerary and agent activity.
- **Expected:** persisted trip and itinerary, zero model calls and spend.
- **Cleanup:** docker compose down; this leaves the named local PostgreSQL volume. Never add -v casually.

## Lab 02 — Trace LangGraph State

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** agent/state.py, agent/runtime.py, tests/test_agent_runtime.py.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_agent_runtime.py -q
~~~~
- **Observe:** state fields, add_messages, node updates, conditional routing, bounded tool/step counts and terminal status. Trip ID, run ID and thread ID have different lifecycles.

## Lab 03 — Tool Calling Contract

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** tools/registry.py, agent/provider.py and tests/test_domain_and_tools.py.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_domain_and_tools.py -q
~~~~
- **Observe:** registered tool names, Pydantic argument schema, validated invocation and invalid/unknown-tool errors.
- **Expected:** only registry-backed tools execute; fixture values remain marked simulated.

## Lab 04 — Structured Output Failure

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** agent/provider.py, response sanitization and schema tests.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_agent_runtime.py tests/test_model_budget.py -q
~~~~
- **Observe:** parse/schema rejection, sanitized evidence and bounded failure.
- **Expected:** malformed output is not an itinerary. Never copy secret-like test values into logs.

## Lab 05 — Direct vs Hybrid

- **Class:** OFFLINE_REPLAY.
- **Read:** evaluation/planning_strategies.py, frozen prospective results and evaluator tests.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_planning_strategies.py tests/test_final_live_prospective_runner.py -q
~~~~
- **Observe:** the same saved proposal assessed by Direct and candidate-constrained Hybrid. This is not a new model call or a second independent task.
- **Expected:** preserve unknown/infeasible statuses and scoring limitations.

## Lab 06 — Change an OR-Tools Constraint

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** planning/optimizer.py and tests/test_optimizer.py.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_optimizer.py -q
~~~~
- **Exercise:** copy a scenario locally and change exactly one budget or maximum-driving value; do not edit frozen source/evidence.
- **Expected:** solver output may change; validator independently checks the candidate.

## Lab 07 — Reflection Repair

- **Class:** FRESH_OFFLINE_TEST, seeded-error control only.
- **Read:** runtime replan/validation nodes and reflection tests.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_reflection_research.py tests/test_reflection_natural_study.py -q
~~~~
- **Observe:** injected failure can exercise a bounded repair route. The natural-error pilot had eight initial successes and zero natural errors, so repair rate is not estimable.
- **Expected:** report seeded correction separately.

## Lab 08 — Memory Retrieval

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** memory/context.py, memory/embeddings.py and memory dataset.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_memory_context.py -q
~~~~
- **Observe:** structured, lexical, embedding and hybrid ranking, applicability/provenance and current-request precedence.
- **Expected:** the no-cue example is a case study, not a universal ranking.

## Lab 09 — Context Compression

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** memory/context.py build_context_preview and context-strategy tests.
- **Command:** same targeted test as Lab 08.
- **Exercise:** vary context_strategy in a local fixture; compare hard constraints, permissions, sources and task state.
- **Expected:** bounded context must not silently drop a hard constraint.

## Lab 10 — Multi-Agent Runtime

- **Class:** FRESH_OFFLINE_TEST, fixture/offline architecture.
- **Read:** agent/multi_agent.py and tests/test_multi_agent.py.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_multi_agent.py -q
~~~~
- **Observe:** sequential order, supervisor dispatch, parallel fan-out/merge, shared budgets and final validation.
- **Expected:** more workers do not imply higher quality.

## Lab 11 — Route and Weather Evidence

- **Class:** OFFLINE_REPLAY.
- **Read:** planning/live_observations.py and the two replay scripts under research/scripts.
- **Commands:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_live_planning_observations.py -q
Set-Location ..
backend/.venv/Scripts/python.exe research/scripts/replay_route_weather_solver_smoke.py
backend/.venv/Scripts/python.exe research/scripts/replay_route_weather_dynamic_replan.py
~~~~
- **Observe:** provider, freshness, solver-input marking and persisted revision. Historical snapshots are not current traffic or new API calls.

## Lab 12 — Independent Evaluation

- **Class:** FRESH_OFFLINE_TEST.
- **Read:** evaluation/gate_e_protocols.py, planning_strategies.py and metric tests.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_gate_e_protocols.py tests/test_evaluation_metrics.py -q
~~~~
- **Observe:** dataset hash, split checks, evaluator checks and score computation.
- **Expected:** distinguish task success, infeasibility, violation and unknown data.

## Lab 13 — DSPy Research Analysis

- **Class:** OFFLINE_REPLAY.
- **Read:** frozen DSPy results in research/results/v1.1.0/ and docs/research/v2.0-dspy-gate-review.md.
- **Exercise:** compare label correction, baseline, candidate, validation score, selected prompt and usage ledger.
- **Expected:** 122 historical requests; corrected b2 validation 0.9201 → 0.9201; prompt unchanged. Do not start optimization.

## Lab 14 — CPU Policy Learning

- **Class:** FRESH_OFFLINE_TEST; CPU only.
- **Read:** learning/contextual_bandit.py and contextual-bandit/policy-environment tests.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_contextual_bandit.py tests/test_policy_environment.py -q
~~~~
- **Observe:** arm scores, exploration term, update count and deterministic metrics. No LLM weights change.

## Lab 15 — Agent Lightning Trace

- **Class:** RECORDED_LIVE_EVIDENCE plus FRESH_OFFLINE_TEST.
- **Read:** learning/agent_lightning.py, live trace test and recorded v1.1.0 rollout JSON.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_agent_lightning_live_trace.py -q
~~~~
- **Observe:** 14 native events, 3 tool events, 1 reward event; training eligible false, IS_TRAIN=false, optimizer steps zero, weight updates zero.
- **Expected:** integration trace validation only. Do not launch VERL or download a model.

## Lab 16 — Production Reliability

- **Class:** FRESH_OFFLINE_TEST plus PRIOR_INTEGRATION_EVIDENCE for DB/browser restart.
- **Read:** agent/budget.py, usage_ledger.py, tests/test_model_budget.py and test_usage_ledger.py. PostgreSQL and Chromium restart acceptance is recorded in v2.0.0 acceptance.
- **Command:**
~~~~powershell
Set-Location backend
.venv/Scripts/python.exe -m pytest tests/test_model_budget.py tests/test_usage_ledger.py -q
~~~~
- **Observe:** reserve/settle, unknown usage, event-hash verification and idempotency. No provider invocation.

## Execution record

The v2.0.0 release contains historical local and remote acceptance evidence. This study edition is verified with targeted offline tests. Its final build record lists exact commands and outputs. Historical live model and route evidence is never counted as a new lab execution.
