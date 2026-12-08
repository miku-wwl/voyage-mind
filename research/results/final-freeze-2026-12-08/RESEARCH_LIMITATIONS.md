# Research Limitations and External Gates

## Statistical and protocol limits

- Gate E V9–V11 contains six tasks per strategy. The arms differ in tools and solver access as well as agent count. The study is a low-N live pilot, not evidence for a general strategy ranking.
- V10 no-cue memory findings are from one task. Recall metrics do not substitute for task success; Hybrid Full History is a concrete counterexample where recall succeeded but the task failed.
- The natural-error Reflection study had zero natural errors among eight successful first-pass candidates. Its repair rate is not estimable. Seeded-error studies remain separate.
- DSPy/GEPA's b1 labels are invalid for efficacy. Corrected b2 had no metric gain on 26 synthetic validation examples, no prompt change, and no held-out or human-blind generalization evidence.
- LinUCB and experience-guided results are CPU synthetic simulator outcomes. They did not call an LLM or update model weights. The LinUCB result has higher modeled resource cost; the experience-guided arm regressed against both no-experience and frozen-LinUCB comparisons.
- Agent Lightning verified a single live rollout integration, not native optimization. No optimizer update, model-weight training, or GPU/cloud training was executed.
- The 24-task deterministic prospective proof evaluates the constrained solver, not live-model generalization. The six-task live study is small and uses one model alias and saved route evidence. Hybrid's evaluator does not independently type-score unknown fields on infeasible outputs.
- Previously public held-out answers and mappings are not blind materials. Independent evaluation requires a new unexposed challenge set, sealed key, and a separate reviewer.

## Product and provider limits

- OSRM and Open-Meteo observations are historical, low-volume examples. They do not represent live traffic, closures, official weather warnings, inventory, or booking guarantees.
- Static and simulated costs, activities, schedules, and availability remain estimates. VoyageMind does not book, pay, or verify hotel, flight, rental-car, or activity inventory.
- The natural-error and final prospective tasks use static catalogs and/or saved route evidence. They do not establish end-to-end real-world itinerary reliability.
- Current travel provider terms, attribution, caching, and use limits still apply. Public demo endpoints must not be used for load testing.

## Security and release limits

- GitGuardian finding 33046154 is still failed on the historical PR commit. Source inspection strongly supports a synthetic redaction-test origin, and the current test fixture has been replaced with an explicit synthetic marker, but the dashboard status and remote secret validity have not been checked. The event is not marked resolved.
- PR #13 is not merged. Until the finding is reviewed and all required checks pass, there is no final main SHA, final-main CI run, candidate release tag, or new public container digest.
- Docker Hub CLI is not authenticated. Push permission is unverified; no candidate image was pushed or pulled by digest.
- The historical AWS estimate includes USD 0.011583 unknown usage. The final provider invoice has not been checked; no new Bedrock inference was performed.
- Historical SHA256 records for `research/results/v1.1.0/DEEPSEEK_MODEL_USAGE_LEDGER.json` and `research/results/v1.1.0/README.md` do not match current bytes and were not found in local path history. The mismatches remain visible in the unified manifest; no replacement historical hash is inferred.

## Advanced external work

- Agent Lightning native optimization and LLM weight training require a compatible, authorized trainable model and compute path. The official path inspected uses VERL/vLLM and GPU infrastructure; no GPU or cloud training was authorized.
- Independent blind human review requires an independent reviewer and a fresh sealed task/key package. Existing public answer maps are not eligible as blind material.
- AWS billing closure requires account-owner review of the final bill and the previously unknown usage.
