# VoyageMind final research closure index — 2026-12-08

| File | Purpose |
| --- | --- |
| `FINAL_RESEARCH_REPORT.md` | Overall finding, gate results, costs, engineering status, and release decision. |
| `FINAL_ACCEPTANCE.json` | Machine-readable gate states and blockers. |
| `COST_RECONCILIATION.json` | Cumulative DeepSeek and AWS limits, estimates, unknowns, and this closure's recorded new usage. |
| `ARCHITECTURE_REVIEW.md` | Design changes, safety properties, and production risks. |
| `RUNTIME_RELIABILITY_REPORT.md` | Reservation, settlement, unknown usage, idempotency, and persistence evidence. |
| `GATE_E_V5_AUDIT.json` | Existing V5 partial result, verified immutable artifact hashes, historical cost inclusion, and the later no-API fail-closed preflight. |
| `DSPY_OPTIMIZATION_RESULTS.json` | Three DSPy run dispositions: one zero-call adapter failure, one exploratory run with invalid hidden-default labels, and the corrected bounded no-gain GEPA pilot. |
| `DSPY_VALIDATION_RESULTS.csv` | Compact baseline/candidate comparison and acceptance disposition for the two validation runs. |
| `BROWSER_E2E_CURRENT.json` | Current branch source-bound Chromium E2E summary, isolated DB, fixture settings, and public held-out exposure. |
| `AGENT_LIGHTNING_RESULTS.json` | Prior native local rollout evidence and clear separation from training. |
| `POLICY_LEARNING_RESULTS.json` | Three-seed CPU policy study summary. |
| `CPU_POLICY_LEARNING_V2.json` | Full raw CPU study result. |
| `INDEPENDENT_EVALUATION_RESULTS.json` | Public held-out split processed by Fixture/deterministic E2E after DSPy freeze; independent and human-blind model evaluation remains unexecuted. |
| `REAL_WORLD_TOOL_VALIDATION.md` | Prior public-provider smoke and current integration gap. |
| `LOCAL_RUNTIME_VALIDATION.md` | Local tests, dependency audits, builds, and warnings. |
| `FRONTEND_VISUAL_QA.md` / `browser-evidence/` | Desktop/mobile Chromium visual review and 21 captures. |
| `SECURITY_VALIDATION.md` | Dependency audits, passed GitHub full-history secret scan, and configured Trivy image gates. |
| `CONTAINER_PUBLICATION.json` | Local and CI image build/runtime evidence; Trivy gates passed; registry push withheld until rights are verified. |
| `LEARNING_GUIDE.md` | Chinese replication instructions, learning goals, and self-checks. |
| `REPRODUCIBILITY.md` | Merged main SHA, current research checkpoint, DSPy target protocol, dataset hash, budgets, seeds, and safe reproduction sequence. |
| `RESEARCH_LIMITATIONS.md` | Explicit limits that keep this release at `PARTIAL_GO`. |
| `E2E_RUN_SUMMARY.json` | Browser workflow and restart persistence summary without raw run identifiers. |

The preceding `closure-2026-12-07/` directory and all original raw experiment artifacts remain intact.
