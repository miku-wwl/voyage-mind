# Research roadmap

This file records stage outcomes and the next research checkpoints. Research results remain separate from product-release readiness.

## Checkpoints

| Stage | Status | Evidence / constraint |
| --- | --- | --- |
| v0.1.1 Runtime and container distribution | Baseline tagged on `main` | `54fb7fadd4abd74a6d43e2cfb6910292a7e33b96` |
| v0.2.0 Planning research | `PARTIAL_GO` | Deterministic and fixture-backed planning comparisons passed; `LLM_DIRECT`, `PLAN_AND_EXECUTE`, and `REFLECTION` remain unimplemented. No stable release. See [v0.2.0 acceptance](research/v0.2.0-planning-research-acceptance.md). |
| v0.3.0 Memory and context | `PARTIAL_GO` | CRUD, context strategies, offline evaluator, PostgreSQL migration, and browser flow passed. Retrieval is deterministic lexical overlap on 8 synthetic cases; no vector or live-model validation. No stable release. See [v0.3.0 acceptance](research/v0.3.0-memory-context-acceptance.md). |
| v0.4.0 Multi-agent coordination | `PARTIAL_GO` | Four strategies passed 72/72 authored scenarios with zero hard-constraint violations. Multi-agent did not improve success over the single-agent fixture; local parallel latency was higher than sequential and does not model provider I/O. No live-model or real-provider validation and no stable release. See [v0.4.0 acceptance](research/v0.4.0-multi-agent-acceptance.md). |
| v0.5.0 Real-world tools and MCP | `PARTIAL_GO` | Read-only Nominatim, OSRM, and Open-Meteo calls returned live public city observations; the local browser/API synthetic comparison matched 14/14 fields on one case. Backend/frontend tests and isolated PostgreSQL integration passed. Each runtime image has eight disclosed low-severity OS-package findings with no scanner-listed fix; no high/critical finding was reported. Provider access defaults off, observations are not persisted or merged into itineraries, and no LLM-driven browser injection test ran. See [v0.5.0 acceptance](research/v0.5.0-real-world-tools-acceptance.md). |
| v0.6.0 Agent optimization | `PARTIAL_GO` | Added a 136-case, four-split synthetic dataset, unified evaluation manifests/exports/comparisons, observable fixture trajectories, and a budget-guarded DSPy GEPA entry point. Five offline strategies tied at 92.31% on 78 scorable non-held-out cases; the isolated Docker/Chromium workflow and database persistence passed. Live optimization and held-out evaluation remain `NOT_EXECUTED`; an optional dependency advisory remains open. See [v0.6.0 acceptance](research/v0.6.0-agent-optimization-acceptance.md) and [live-model budget proposal](research/LIVE_MODEL_EXPERIMENT_BUDGET.md). |
| v0.7.0 Agent learning | `PARTIAL_GO` | Added a reward engine, manually reviewed synthetic TRAIN experiences, a frozen CPU category router, and an allowlisted Agent Lightning handoff. Five TRAIN and five VALIDATION fixture runs persisted across PostgreSQL/backend restarts; Chromium desktop/dark/mobile acceptance passed after a responsive layout fix. Learned and experience-guided replay did not improve on the fixed baseline; no live model, native Agent Lightning/VERL, weight training, or held-out evaluation ran. See [v0.7.0 acceptance](research/v0.7.0-agent-learning-acceptance.md). |
| v0.9.0 Product integration | `PARTIAL_GO` | Integrated product/research workspaces, evidence-backed dashboard comparisons, nine limitation-labeled demonstrations, and template-only form loading. Frontend lint/build and 76 tests passed; backend 106 non-integration + 3 PostgreSQL integration tests passed; isolated Docker/Chromium E2E passed with 5/5 comparable VALIDATION strategies, frozen policy and experience replay, and no mobile horizontal overflow. The 10 learning runs all match source `ff08b5e`; 130 synthetic TRAIN experiences passed scripted provenance/range checks and were approved by that workflow (not a manual review). All learning results tie the fixed baseline. Live LLM strategies, live-model checks, weight training, and held-out evaluation remain `NOT_EXECUTED`/sealed. See [v0.9.0 acceptance](research/v0.9.0-product-integration-acceptance.md). |

## Research safeguards

- Keep live-model validation, fixture results, and deterministic solver results clearly labeled as separate evidence.
- Do not use paid model or embedding APIs, GPUs, cloud resources, booking, or payment tools without separate authorization.
- Add vector retrieval only when a measured need, compatible migration plan, and authorized embedding option support it.
- Keep datasets, source hashes, experiment outputs, cost status, and limitations with each stage report.

## Follow-on questions

- v0.2: implement and compare direct LLM planning, plan-and-execute, and reflection against the deterministic baseline when suitable model access is authorized.
- v0.3: broaden memory cases with independent and adversarial examples; evaluate retrieval precision and constraint handling before considering embeddings.
- v0.4: compare all three orchestration patterns with the single-agent fixture. Success tied at 72/72; parallel did not beat sequential local latency. Live-provider latency, actual model tokens/cost, and independent benchmark data remain open.
- v0.5: public live read-only calls verified geocoding, road routing, and weather once each at zero provider cost. The API-vs-browser comparison used one synthetic case and no LLM; provider uptime, commercial rights, real-place search, flights, stays, and LLM injection resistance remain untested or unavailable.
- v0.6: preserve the 30- and 72-scenario datasets and add a separate 136-case four-split set. Offline fixtures and the evaluation contract are implemented. Paid GEPA optimization is `NOT_EXECUTED`; held-out remains unopened. `diskcache==5.6.3` remains an optional-extra advisory until an upstream fixed release is available.
- v0.7: the frozen CPU router and experience modes replayed existing synthetic VALIDATION outcomes and matched the deterministic fixed baseline; they did not generate adaptive trajectories. Keep the held-out split sealed and live/model-weight work `NOT_EXECUTED` until its authorization and validation prerequisites are satisfied.
- v0.9: product integration is locally accepted with a `PARTIAL_GO` research verdict. Continue through v1.0 final engineering, security, packaging, and release-candidate gates while retaining `NOT_RUN`/`N/A` for missing experiments. Do not represent fixture replay as live-agent validation or learning improvement.
