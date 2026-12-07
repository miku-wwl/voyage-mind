# VoyageMind Research Index

## Scope

VoyageMind studies whether autonomous agents improve travel planning under incomplete information and real-world constraints. The v1.0.0 baseline is a research-ready product and offline fixture suite, not evidence that live LLM agents improve travel planning. This v2.0.0 research branch preserves that baseline and has begun bounded live provider pilots.

## Current evidence

| Area | v1.0.0 evidence status | Main limitation |
| --- | --- | --- |
| Planning strategies | Offline comparison completed on TRAIN and VALIDATION | One run per strategy/split; 8 of 34 cases per run were NOT_TESTED |
| Memory and context | Offline synthetic comparison completed | Eight scenarios; lexical keyword overlap, no embedding model |
| Multi-agent | Offline fixture comparison completed | No live model calls; extra workers did not improve task success |
| Reward and CPU policy | Historical category-router replay plus fresh CPU LinUCB simulation pilot | Fresh pilot: 26 TRAIN online episodes, zero exploration, 26/26 DEVELOPMENT success for all four routers; no measured improvement, public split, no live-model evidence. |
| DSPy/GEPA | Integration and gated runner prepared | Live prompt optimization NOT_EXECUTED |
| Phase 0 research repair | Implemented and offline-tested | Historical failures remain preserved; live data and live LLM checks remain untested |
| Live LLM agents | DeepSeek and AWS Bedrock Gate A both returned `NO_GO`; all paid downstream gates are blocked | DeepSeek passed 4/5 correction cases but exhausted its tool-call cap on infeasible-budget handling. Both AWS Converse attempts returned `ValidationException`; USD 0.011583 remains unknown, with no model response or tool call observed. |
| DeepSeek provider and Gate A | Two five-case batches returned `NO_GO`; the corrected batch passed 4/5 cases | Total 40 calls, USD 0.034627 estimated spend, no unknown or reserved costs. The infeasible-budget case exhausted the eight-tool-call limit before handoff; no downstream paid phase started. |
| Agent Lightning native rollout/training | Bounded WSL local rollout/event integration passed after one cleanup retry; native optimization NOT_TESTED; model-weight training BLOCKED. | Two same-condition runs produced five events and reward `0.8889`; the retry only verifies clean shutdown and is not an independent sample. No `model_request` event or training-eligible trajectory. CPU LinUCB is a separate VoyageMind policy pilot, not Agent Lightning training. |
| LLM weight training | NOT_EXECUTED | No model weights were trained or changed |

The published v1.0.0 verdict remains `PARTIAL_GO`. A passing software test or fixture result does not change a live-research status.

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
