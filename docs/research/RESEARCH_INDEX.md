# VoyageMind Research Index

## Scope

VoyageMind studies whether autonomous agents improve travel planning under incomplete information and real-world constraints. The v1.0.0 baseline is a research-ready product and offline fixture suite, not evidence that live LLM agents improve travel planning.

## Current evidence

| Area | v1.0.0 evidence status | Main limitation |
| --- | --- | --- |
| Planning strategies | Offline comparison completed on TRAIN and VALIDATION | One run per strategy/split; 8 of 34 cases per run were NOT_TESTED |
| Memory and context | Offline synthetic comparison completed | Eight scenarios; lexical keyword overlap, no embedding model |
| Multi-agent | Offline fixture comparison completed | No live model calls; extra workers did not improve task success |
| Reward and CPU policy | Offline reward and frozen category-router comparison completed | Router matched but did not outperform the deterministic baseline |
| DSPy/GEPA | Integration and gated runner prepared | Live prompt optimization NOT_EXECUTED |
| Phase 0 research repair | Implemented and offline-tested | Historical failures remain preserved; live data and live LLM checks remain untested |
| Live LLM agents | BLOCKED / NOT_TESTED | No API key, base URL, versioned price card, or paid-call authorization |
| Agent Lightning native rollout/training | NOT_EXECUTED | No native training runtime or GPU was used |
| LLM weight training | NOT_EXECUTED | No model weights were trained or changed |

The published v1.0.0 verdict remains `PARTIAL_GO`. A passing software test or fixture result does not change a live-research status.

## Start here

- [Research results](RESEARCH_RESULTS.md) summarizes the frozen findings and the negative results.
- [Reproducibility](REPRODUCIBILITY.md) records source and dataset hashes, run identifiers, and the offline command.
- [v1.1.0 preflight](v1.1.0-preflight.md) records the Phase 0 repair, the verified checks, and the still-blocked live Gate A.
- [v1.1.0 live smoke protocol](v1.1.0-live-smoke-protocol.md) preregisters the first pilot and records that its private failure-injection harness has fixture coverage; live execution still requires budget authorization and provider configuration.
- [Stage-gated API budget proposal](LIVE_MODEL_EXPERIMENT_BUDGET.md) follows the required v1.1 through v2.0 order and keeps GPU, cloud training, and paid travel-provider calls outside the pending API budget.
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
