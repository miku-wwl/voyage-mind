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
- VoyageMind is a research-oriented planning product, not a commercial booking platform. Lodging prices, activity prices, live inventory, and bookings remain simulated or unknown.

## Security and release limits

- GitGuardian finding 33046154 is still failed on the historical PR commit. Source context supports a redaction-test fixture, but detector, credential provenance, validity, current occurrence, and potential account origin remain unverified. The account dashboard has not yet been authenticated; the finding is not marked ignored, resolved, or false positive.
- PR #13 is not merged. Exact candidate `c6a53fa986a1024a309e288c1d7217ad1d0e64f4` passed Secret scan and product CI in run 48074648354, but GitGuardian failed on finding 33046154. The report-refresh commit requires its own exact-head CI. Until the finding is reviewed and all required checks pass, there is no final main SHA, final-main CI run, release tag, or new public container digest.
- Docker Credential Helper stores a Docker Hub credential for username `minglai`; active credential validity and Namespace write permission are unverified. No v2.0.0 image was pushed or pulled by digest.
- The historical AWS estimate includes USD 0.011583 unknown usage. The final provider invoice has not been checked; no new Bedrock inference was performed. AWS read-only identity is available, but the Cost Explorer API was not called because each request costs USD 0.01; a free account-console review remains pending.
- Historical SHA256 records for `research/results/v1.1.0/DEEPSEEK_MODEL_USAGE_LEDGER.json` and `research/results/v1.1.0/README.md` do not match current bytes and were not found in local path history. The mismatches remain visible in the unified manifest; no replacement historical hash is inferred.

## Advanced external work

- The user has moved Agent Lightning native optimization and GPU LLM weight training to follow-up research; they are not hard gates for the stable product release. No GPU or cloud training was authorized or created.
- The user has moved independent blind human review to follow-up research; it remains NOT_EXECUTED. It will require an independent reviewer and a fresh sealed task/key package. Existing public answer maps are not eligible as blind material.
- AWS billing closure requires account-owner review of the final bill and the previously unknown usage.

## Release scope decision

The owner approved stable product v2.0.0 after ordinary security, merge, main-CI, container, research-archive, textbook, and download-verification gates pass. The original full research scope remains PARTIAL_GO; this release does not claim that advanced training, independent blind evaluation, or AWS billing has been completed.
