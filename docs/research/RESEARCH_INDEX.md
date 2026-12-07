# VoyageMind Research Index

## Scope

VoyageMind studies whether autonomous agents improve travel planning under incomplete information and real-world constraints. The v1.0.0 baseline is a research-ready product and offline fixture suite, not evidence that live LLM agents improve travel planning. This v2.0.0 research branch preserves that baseline and has begun bounded live provider pilots.

## Current evidence

| Area | v1.0.0 evidence status | Main limitation |
| --- | --- | --- |
| Planning strategies | Offline comparison plus bounded live Gate B pilot (20/24 paired arms passed); CPU solver audit corrected a deterministic exclusion defect offline | Six synthetic tasks; one run per arm; no inference about real travel feasibility |
| Memory and context | Historical lexical and local embedding results plus partial live V2/V3 and all eight V4 arms on the final memory case (8/8 task-success checks) | Synthetic cases; V2/V3 summaries exceeded schema length; V4's 300-character prompt limit was exceeded by 7/8 outputs even though all passed the 500-character schema |
| Multi-agent | V5 completed direct and sequential arms for the final case; supervisor stopped with an observability-limited runtime error and parallel was blocked | Only direct/sequential completed on both tasks; supervisor/parallel comparisons incomplete; no multi-agent conclusion |
| Reward and CPU policy | Historical category-router replay plus fresh CPU LinUCB simulation pilot | Fresh pilot: 26 TRAIN online episodes, zero exploration, 26/26 DEVELOPMENT success for all four routers; no measured improvement, public split, no live-model evidence. |
| DSPy/GEPA | Preparation-only; live optimization blocked after Gate E stopped partial | 0 model calls, 0 tokens, USD 0.00; current runner is restricted to an explicitly authorized OpenAI endpoint/model and is not configured for the authorized DeepSeek route |
| Phase 0 research repair | Implemented and offline-tested | Historical failures remain preserved; live data and live LLM checks remain untested |
| Live LLM agents | DeepSeek Gate A v2 passed its five registered checks; bounded Gates B–D ran with documented partial/seeded scopes; Gate E V1 stopped pre-inference and V2–V5 stopped on schema/runtime failures. AWS Bedrock remains `NO_GO`. | Gate A v1 and correction failures remain preserved. AWS Converse attempts returned `ValidationException`; USD 0.011583 remains unknown, with no model response or tool call observed. DeepSeek transaction-level billing is unavailable; the sanitized token-price estimate through Gate E V5 is USD 0.212263. |
| DeepSeek provider and Gate A | Two initial/correction batches were `NO_GO`; the separately bounded Gate A v2 run passed all five registered checks | Three Gate A batches: 60 calls, USD 0.051385 estimated spend, no unknown or reserved costs. These are token-price estimates, not a transaction-level billing statement. |
| Agent Lightning native rollout/training | Bounded WSL local rollout/event integration passed after one cleanup retry; native optimization NOT_TESTED; model-weight training BLOCKED. | Two same-condition runs produced five events and reward `0.8889`; the retry only verifies clean shutdown and is not an independent sample. No `model_request` event or training-eligible trajectory. CPU LinUCB is a separate VoyageMind policy pilot, not Agent Lightning training. |
| LLM weight training | NOT_EXECUTED | No model weights were trained or changed |

The published v1.0.0 verdict remains `PARTIAL_GO`. A passing software test or fixture result does not change a live-research status.

The current v2.0 research branch also remains `PARTIAL_GO`, not a completed v2.0.0 release: DeepSeek Gate A passed, Gates B–D produced bounded results with documented limitations, Gate E stopped partial after every registered case had been exposed, and DSPy stayed preparation-only. AWS Bedrock Gate A remains `NO_GO`; the two request attempts retain unknown usage and final billing is pending. No model weights, GPU/cloud training, paid travel calls, or persistent AWS resources were used.

The 2026-12-08 final closure adds a project-wide cumulative usage ledger, local reliability/security acceptance, a fresh three-seed CPU policy study, and browser/runtime evidence. It remains `PARTIAL_GO`: this closure made zero billable DeepSeek requests, opened no held-out data, ran no DSPy optimization or weight training, and did not publish container images. See [`closure-2026-12-08`](../../research/results/v1.1.0/closure-2026-12-08/RESEARCH_INDEX.md) for the dated evidence package and [`closure-2026-12-08/FINAL_ACCEPTANCE.json`](../../research/results/v1.1.0/closure-2026-12-08/FINAL_ACCEPTANCE.json) for machine-readable gates.

## Start here

- [Research results](RESEARCH_RESULTS.md) summarizes the frozen findings and the negative results.
- [Reproducibility](REPRODUCIBILITY.md) records source and dataset hashes, run identifiers, and the offline command.
- [v1.1.0 preflight](v1.1.0-preflight.md) records the Phase 0 repair, the verified checks, and the still-blocked live Gate A.
- [Gate A v2 live result](v1.1.0-gate-a-v2-results.md) records the single failed Bedrock request, the unknown-cost hold, the post-run billing query, and the offline adapter correction.
- [DeepSeek provider discovery and Gate A protocol](v1.1.0-deepseek-provider-discovery.md) records local API availability, read-only balance/model checks, the official price card, and the separate USD 0.25 campaign ceiling.
- [DeepSeek Gate A correction addendum](v1.1.0-deepseek-gate-a-correction-addendum.md) records the one identifier-capture retest without changing the five task cases or cumulative budget batch.
- [AWS Bedrock Gate A correction addendum](v1.1.0-bedrock-gate-a-correction-addendum.md) records the one bounded retry after Nova schema normalization and restoration of its unknown-cost ledger hold; it also returned `NO_GO`.
- [CPU contextual policy-learning pilot](v2.0-cpu-policy-learning-pilot.md) records the preregistered offline experiment, its zero-exploration negative result, and reproducible runner.
- [Agent Lightning feasibility and native rollout probe](v2.0-agent-lightning-feasibility.md) records current official requirements, local runtime inspection, the preregistered CPU rollout, and the blocked training scope.
- [2026-12-08 final closure](../../research/results/v1.1.0/closure-2026-12-08/RESEARCH_INDEX.md) records cumulative budget reconciliation, local engineering checks, the CPU policy rerun, visual/browser evidence, and unresolved release gates.
- [Gate E memory and multi-agent live protocol](v2.0-memory-multiagent-live-protocol.md) records the frozen stage limits and execution gates; the [local embedding diagnostic](../../research/results/v1.1.0/MEMORY_EMBEDDING_OFFLINE_DIAGNOSTIC_V1.json) uses no model/API calls.
- [Gate E V2 correction amendment](v2.0-memory-multiagent-live-v2-amendment.md) records the separate, unexposed correction batch after the V1 pre-provider stop.
- [Gate E V2 post-run audit](../../research/results/v1.1.0/GATE_E_V2_POST_RUN_AUDIT.md) reconciles its four calls, schema failure, and zero unknown usage.
- [Gate E V3 uncalled-case amendment](v2.0-memory-multiagent-live-v3-amendment.md) registered only unexposed cases; the [V3 post-run audit](../../research/results/v1.1.0/GATE_E_V3_POST_RUN_AUDIT.md) records its second output-schema stop and USD `0.001848` settled cost.
- [Gate E V4 concise-summary amendment](v2.0-memory-multiagent-live-v4-amendment.md) registered the final unexposed memory case and both uncalled multi-agent cases with a shorter summary instruction.
- [Gate E V4 post-run audit](../../research/results/v1.1.0/GATE_E_V4_POST_RUN_AUDIT.md) records eight successful memory decisions, the 7/8 prompt-length deviation, the supervisor output-schema stop, and reconciled cost.
- [Gate E V5 supervisor-output amendment](v2.0-memory-multiagent-live-v5-amendment.md) registers a strict `worker_roles` prompt correction for only the unexposed multi-agent case, within the remaining USD `0.109909` Gate E phase allocation.
- [Gate E V5 post-run audit](../../research/results/v1.1.0/GATE_E_V5_POST_RUN_AUDIT.md) records the final-case direct/sequential results, supervisor runtime failure, missing raw output, and reconciled costs.
- [DSPy gate review](v2.0-dspy-gate-review.md) and [DSPy gate status](../../research/results/v1.1.0/DSPY_GATE_STATUS.json) record the zero-call preparation, prerequisite/provider blockers, and sealed held-out split.
- [v2.0 live research close](v2.0-live-research-close.md) summarizes DeepSeek Gates A–E, DSPy/Agent Lightning status, and reconciled AWS and DeepSeek estimates.
- [Gate A v2 raw results and ledgers](../../research/results/v1.1.0/README.md) contain the preserved provider evidence, cumulative sanitized usage ledgers, and latest Cost Explorer snapshot.
- [Gate A v2 dataset](../../backend/app/evaluation/datasets/live-tool-calling-gate-a-v2.json) preserves the five original smoke tasks while pinning the AWS model, region, prices, and run limits.
- [Stage-gated API budget](LIVE_MODEL_EXPERIMENT_BUDGET.md) records the USD 5 authorization, USD 4 operational cap, USD 1 reserve, Cost Explorer charges, and ordered phase ceilings.
- [v1.0.0 evidence files](../../research/results/v1.0.0/README.md) index the retained scenario-level data and raw run exports.
- [Research roadmap](../RESEARCH_ROADMAP.md) lists the ordered research phases.
- [Full historical closure archive](https://github.com/miku-wwl/temp-temp/tree/def8fc7953ad458b678522afb97a41990afd5968/VoyageMind-v1.0.0-research-closure) remains in the read-only `temp-temp` snapshot at commit `def8fc7953ad458b678522afb97a41990afd5968`.

## Research integrity rules

- Keep historical datasets and result rows immutable. New corrections and experiments receive new source and result versions.
- Distinguish offline fixtures, live model requests, real provider observations, replayed outcomes, and newly executed trajectories.
- Treat solver optimality, modeled feasibility, and real-world feasibility as separate claims.
- Preserve failures, `NOT_TESTED`, `BLOCKED`, and `NOT_EXECUTED` rows.
- Do not open the public `HELD_OUT_TEST` split and call it blind evaluation. Its source data are visible in the repository.
- Keep API, embedding, travel-provider, and training costs at zero unless the user authorizes a specific budget.
