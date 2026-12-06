# Research roadmap

This file records stage outcomes and the next research checkpoints. Research results remain separate from product-release readiness.

## Checkpoints

| Stage | Status | Evidence / constraint |
| --- | --- | --- |
| v0.1.1 Runtime and container distribution | Baseline tagged on `main` | `54fb7fadd4abd74a6d43e2cfb6910292a7e33b96` |
| v0.2.0 Planning research | `PARTIAL_GO` | Deterministic and fixture-backed planning comparisons passed; `LLM_DIRECT`, `PLAN_AND_EXECUTE`, and `REFLECTION` remain unimplemented. No stable release. See [v0.2.0 acceptance](research/v0.2.0-planning-research-acceptance.md). |
| v0.3.0 Memory and context | `PARTIAL_GO` | CRUD, context strategies, offline evaluator, PostgreSQL migration, and browser flow passed. Retrieval is deterministic lexical overlap on 8 synthetic cases; no vector or live-model validation. No stable release. See [v0.3.0 acceptance](research/v0.3.0-memory-context-acceptance.md). |
| v0.4.0 Multi-agent coordination | Next candidate | Compare single agent, sequential specialists, supervisor/workers, and parallel research using a shared budget and the same offline task suite. |

## Research safeguards

- Keep live-model validation, fixture results, and deterministic solver results clearly labeled as separate evidence.
- Do not use paid model or embedding APIs, GPUs, cloud resources, booking, or payment tools without separate authorization.
- Add vector retrieval only when a measured need, compatible migration plan, and authorized embedding option support it.
- Keep datasets, source hashes, experiment outputs, cost status, and limitations with each stage report.

## Follow-on questions

- v0.2: implement and compare direct LLM planning, plan-and-execute, and reflection against the deterministic baseline when suitable model access is authorized.
- v0.3: broaden memory cases with independent and adversarial examples; evaluate retrieval precision and constraint handling before considering embeddings.
- v0.4: test task decomposition, handoff, isolated context, conflict resolution, partial failure, cancellation, duplicate tool calls, shared budgets, and parallel efficiency.
- v0.5: research read-only data providers, MCP, and browser use while preserving source, license, freshness, and live/synthetic labels.
- v0.6–v1.0: study optimization and learning only after stable evaluation sets exist; distinguish prompt or policy adaptation from model-weight training.
