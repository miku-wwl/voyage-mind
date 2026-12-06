# Research roadmap

This file records stage outcomes and the next research checkpoints. Research results remain separate from product-release readiness.

## Checkpoints

| Stage | Status | Evidence / constraint |
| --- | --- | --- |
| v0.1.1 Runtime and container distribution | Baseline tagged on `main` | `54fb7fadd4abd74a6d43e2cfb6910292a7e33b96` |
| v0.2.0 Planning research | `PARTIAL_GO` | Deterministic and fixture-backed planning comparisons passed; `LLM_DIRECT`, `PLAN_AND_EXECUTE`, and `REFLECTION` remain unimplemented. No stable release. See [v0.2.0 acceptance](research/v0.2.0-planning-research-acceptance.md). |
| v0.3.0 Memory and context | `PARTIAL_GO` | CRUD, context strategies, offline evaluator, PostgreSQL migration, and browser flow passed. Retrieval is deterministic lexical overlap on 8 synthetic cases; no vector or live-model validation. No stable release. See [v0.3.0 acceptance](research/v0.3.0-memory-context-acceptance.md). |
| v0.4.0 Multi-agent coordination | `PARTIAL_GO` | Four strategies passed 72/72 authored scenarios with zero hard-constraint violations. Multi-agent did not improve success over the single-agent fixture; local parallel latency was higher than sequential and does not model provider I/O. No live-model or real-provider validation and no stable release. See [v0.4.0 acceptance](research/v0.4.0-multi-agent-acceptance.md). |
| v0.5.0 Real-world tools and MCP | Next candidate | Add provider and MCP contracts with read-only fixtures and protocol tests; keep live credentials, billed providers, and external permissions out of scope until separately authorized. |

## Research safeguards

- Keep live-model validation, fixture results, and deterministic solver results clearly labeled as separate evidence.
- Do not use paid model or embedding APIs, GPUs, cloud resources, booking, or payment tools without separate authorization.
- Add vector retrieval only when a measured need, compatible migration plan, and authorized embedding option support it.
- Keep datasets, source hashes, experiment outputs, cost status, and limitations with each stage report.

## Follow-on questions

- v0.2: implement and compare direct LLM planning, plan-and-execute, and reflection against the deterministic baseline when suitable model access is authorized.
- v0.3: broaden memory cases with independent and adversarial examples; evaluate retrieval precision and constraint handling before considering embeddings.
- v0.4: compare all three orchestration patterns with the single-agent fixture. Success tied at 72/72; parallel did not beat sequential local latency. Live-provider latency, actual model tokens/cost, and independent benchmark data remain open.
- v0.5: research read-only data providers, MCP, and browser use while preserving source, license, freshness, and live/synthetic labels.
- v0.6–v1.0: study optimization and learning only after stable evaluation sets exist; distinguish prompt or policy adaptation from model-weight training.
