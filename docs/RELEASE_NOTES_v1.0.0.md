# VoyageMind v1.0.0 — Research-ready Platform

VoyageMind combines a local travel-planning product with an offline Agent research workbench. The default runtime is safe for local demonstrations and repeatable fixture evaluation. This release does not claim that live LLM planning or real travel booking has been validated.

## Included

- Structured trip requests, deterministic constraint optimization, independent itinerary checks, saved revisions, infeasible-request explanations, PostgreSQL persistence, and checkpointed LangGraph runs.
- Read-only provider adapters for geocoding, route, and weather observations; provider calls are explicit, not invoked when the application loads, and their results are not silently merged into an itinerary.
- Memory and context strategies, multi-agent fixture orchestration, versioned evaluation datasets, observable trajectories, failure analysis, reward calculation, frozen CPU policy replay, and an allowlisted Agent Lightning handoff format.
- Product and research workspace modes, a research dashboard that labels missing evidence `NOT_RUN`/`N/A`, and nine guided demonstrations with explicit data sources and limitations.
- Local Docker Compose deployment with PostgreSQL persistence. The default model mode is a fixture; live model calls require explicit credentials, versioned pricing, and non-zero per-run and batch caps.
- The frontend build generates and serves `/THIRD_PARTY_NOTICES.txt` with its production dependency inventory and available license texts. Three MIT-declared packages omit a separate license text in their npm archive; the notice identifies them and links their upstream repositories.

## Evidence and research limits

- Offline evaluations use versioned synthetic scenarios. For `planning-research-v2`, five strategies were run on each of TRAIN and VALIDATION (34 scenarios per run; 26 scored and 8 `NOT_TESTED`). Results are grouped by dataset hash, source revision, and split.
- A scripted v0.9 provenance/range audit inspected and approved 130 synthetic TRAIN experiences. A frozen CPU category router and experience-guided replay tied the fixed baseline at 92.31% task success and mean reward 0.9548; this shows no measured learning gain. The replay uses existing VALIDATION outcomes and creates no new agent trajectories.
- The memory/context fixture contains eight synthetic scenarios and 16 strategy combinations. Character-based token estimates are not provider token counts.
- Direct LLM planning, Plan-and-Execute, and Reflection are not implemented. ReAct, tool-calling, hybrid, and multi-agent paths have fixture-backed behavior, but live-model validation is `NOT_TESTED`.
- DSPy integration provides a bounded, budget-guarded research entry point, but live optimization was not executed. Agent Lightning export rows from fixture runs are ineligible for native training; native Agent Lightning/VERL execution was not performed.
- HELD_OUT_TEST remains sealed. Real model-weight training was `NOT_EXECUTED`.
- The v0.5 stage recorded one-case read-only public geocoding, route, and weather observations. These observations do not validate provider reliability or real trip prices, schedules, or availability. Flights, accommodation inventory, and rental-car providers are not validated.
- Route durations, lodging and activity prices, and availability in the default planning workflow are simulated or deterministic reference estimates. The app has no booking or payment action.

## Release disposition

`FINAL_VOYAGEMIND_V1_0=PARTIAL_GO` while live-agent research and model-weight training remain unexecuted. Product acceptance and engineering acceptance are reported separately in the final acceptance record. Use the container build, source revision, and registry digests recorded for the release; do not infer live-model readiness from an installed consumer subscription or the availability of a provider adapter.
