# Gate A v2 Follow-Up Validation

These checks validate the offline adapter correction and the repository at the follow-up source revision. They do not revalidate AWS Bedrock behavior; no live retry was made.

| Check | Result |
| --- | --- |
| Ruff on provider and focused provider tests | Passed |
| Mypy on backend app | Passed, 46 source files |
| Focused provider/budget tests | 25 passed |
| Full backend suite on isolated PostgreSQL 18.7 after Alembic upgrade | 147 passed, 3 skipped |
| Test database lifecycle | Temporary `tmpfs` database started and removed; no named volume or existing Compose service was changed |
| Docker image for source `8c5b469` | Built locally; OCI revision/version labels verified |
| Runtime image smoke | `langchain-aws 1.10.0`, `boto3 1.44.19`; DSPy and diskcache are absent from the runtime image |
| Docker Scout | 0 Critical, 0 High, 0 Medium, 8 Low across glibc (7) and OpenSSL (1); no fixes reported |

The first full-suite invocation in this follow-up used environment variables that explicitly forced `FIXTURE_MODEL`; five settings tests intentionally constructing another provider then failed on the environment conflict. The invocation was corrected by removing those two overrides while keeping model cost caps at zero. The clean rerun produced the passing result above.

The pre-existing frontend result remains 76 tests passed across 11 files with a successful production build, from the prior committed source revision. No frontend source changed in this follow-up.

The lockfile did not change in this follow-up. The prior dependency audit found two duplicate findings for the existing optional `diskcache 5.6.3` package (PYSEC-2026-2447) without a fixed version; it is not installed in the runtime image.

## CPU contextual policy pilot source

The dated LinUCB protocol correction was committed as `c5853715ee1ac872c048fa893dd17356c1032417`. After that source commit, Ruff passed, Mypy reported no issues across 46 backend application files, the focused policy suite passed 7 tests, and the full backend suite passed 161 tests with 3 skipped in 26.91 seconds. The formal offline runner then completed successfully from the clean source commit and produced the separately hashed `CPU_POLICY_LEARNING_PILOT.json` artifact. A first, pre-correction runner invocation aborted before executing any scenario because a TRAIN task had no dates; the correction and its effect are documented in the registered protocol.

The Agent Lightning native-rollout probe is a separate integration smoke; its results are not represented by these backend test counts.

## Agent Lightning native CPU rollout

Ruff and Python bytecode compilation passed for `backend/scripts/run_agent_lightning_native_probe.py`. An isolated WSL Python `3.12.3` environment ran Agent Lightning `1.0.3` with the repository's locked OR-Tools `9.15.6755`. The actual AGL local API Gateway and `LocalReconciler` launched the VoyageMind worker; the rollout reached `succeeded`, the AGL in-memory API returned five task/action/result/observation/reward events, the independent itinerary validator passed the task checks, and the `voyagemind-reward-v1` reward was `0.8889`. No model request, external API call, or training was made.

The first successful run logged a cleanup warning after its API client closed before controller final reconciliation. The runner's exit order was corrected and the same synthetic task was run once more solely to validate cleanup; the retry recorded the same result and reported `controller_shutdown=CLEAN`. Both raw event bundles are preserved. A post-run process check found no remaining AGL controller or server process. This integration smoke is not included in the backend pytest count and is not an independent policy-learning observation.

## DeepSeek Gate A v2 and Gate B registration

The separately versioned DeepSeek Gate A v2 result passed all five registered acceptance checks: 20 model calls, request and response identifiers recorded for all 20, 31,626 input tokens, 6,052 output tokens, 23 synthetic tool executions, and USD `0.016758` estimated cost. The prior v1 attempts remain preserved as `NO_GO`; the new result does not replace them.

Gate B is preregistered as a six-task, four-arm pilot with SHA-256 `7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833`. Expected feasible labels are backed by independent validator-passing witnesses; infeasible labels have explicit budget lower-bound proofs. Closed-world tools are constrained to the registered fact set, and the open-world deterministic arm is marked as a full-catalog oracle.

| Check | Result |
| --- | --- |
| Ruff on backend app, scripts, and tests | Passed |
| Mypy on backend app | Passed, 49 source files |
| Mypy on both new runner/registration scripts | Passed, 2 source files |
| Python bytecode compilation | Passed |
| Full backend suite | 173 passed, 3 skipped in 31.50 seconds on the final Gate B adapter revision |

These checks did not call a paid model API. A separately budgeted Gate B live execution and its correction protocol are documented below.

## Gate B first live execution and adapter correction

The first registered Gate B execution ran from clean source `8042221af96ec1af2df079c54d990b117302dec2` with the six-task dataset SHA-256 `7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833`. The deterministic solver arm passed its first task. The following direct-plan response returned no parsed proposal, so the paid batch stopped without retry and the other 22 arms were marked blocked. Its response settled as one known model call: 2,178 input tokens, 385 output tokens, USD `0.001116` estimated usage, one request ID and one response ID, with zero reserved or unknown usage. A read-only postflight balance check remained above the registered safety threshold.

The initial adapter recorded only the generic harness failure type and did not preserve visible output or parser diagnostics. The exact model-output failure cause is therefore unknown. `GATE_B_CORRECTION_AMENDMENT.md` freezes a correction using DeepSeek's documented JSON Output mode, explicit schema guidance, independent Pydantic validation, and evidence retention for parse failures. The original dataset and first result remain unchanged. The correction retest uses a new prompt version and output path and retains the same USD `0.25` batch cap, inclusive of the first attempt.

| Offline correction check | Result |
| --- | --- |
| Focused provider and planning-strategy tests | 38 passed |
| Ruff on changed provider, runner, and tests | Passed |
| Mypy on backend app | Passed, 49 source files |
| Mypy on live comparison runner | Passed, 1 source file |
| Python bytecode compilation | Passed |
| Full backend suite after the JSON Output correction | 174 passed, 3 skipped in 33.74 seconds |

## Gate B JSON-mode execution and schema-limit amendment

The JSON-mode retest ran from source `f4daca51b7861c55d83b8fbc44634d9146c8848e`. It completed 15/24 arms: 14 passes, one schema failure, and nine blocked arms. The 21 settled model calls retained 21 request IDs and 21 response IDs, with 60,799 input tokens, 5,452 output tokens, and USD `0.024793` estimated usage. The failed response was preserved in sanitized visible form; the exact Pydantic error was `string_too_long` because its 543-character summary exceeded the 500-character schema maximum. Batch totals, including the initial V1 call, are 22 settled calls, 62,977 input tokens, 5,837 output tokens, USD `0.025909` estimated, and USD `0` reserved or unknown.

Offline-only diagnostic: the unmodified visible response passes `DirectPlanProposal` and the same independent evaluator with a 1,200-character summary limit; it has no hard-constraint violations and preserves all three registered unknowns. V2 remains recorded as failed, and the diagnostic is not used to change its outcome. `GATE_B_SCHEMA_LIMIT_AMENDMENT.md` registers a prospective retest with the larger summary bound and same 600-token output cap.

## Gate B summary-limit correction validation

The prospective schema now allows a concise summary up to 1,200 characters and the prompt states that limit. A focused regression accepts a 900-character summary and rejects 1,201 characters; this does not modify or re-score the V2 result. No paid API call was made during this correction.

| Check | Result |
| --- | --- |
| Ruff on backend app, scripts, and tests | Passed |
| Mypy on backend app | Passed, 49 source files |
| Mypy on both live runner scripts | Passed, 2 source files |
| Python bytecode compilation | Passed |
| Full backend suite | 175 passed, 3 skipped in 29.64 seconds |

## Gate B complete V3 execution

The schema-limit correction run used source `a4dbcbb242d61913f04ee4ee1d8224346b08b25f`, the unchanged dataset SHA-256 `7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833`, and prompt version `voyagemind-gate-b-planning-strategies-json-schema-v3`. All 24 arms executed: 20 passed and four failed evaluations. The 42 model calls retained 42 request IDs and 42 response IDs, used 99,085 input tokens and 10,224 output tokens, and cost USD `0.042011` estimated. V1–V3 database batch totals are USD `0.067920` estimated, USD `0` reserved, USD `0` unknown, and USD `0.182080` remaining under its USD `0.25` cap. The postflight balance API check remained above the registered cushion; amounts were not stored.

The failures are task outcomes, not provider or harness errors: two direct open-world responses and one tool-only open-world response reported `INSUFFICIENT_DATA`; the raw deterministic open North Island plan violated `excluded_places` because the full static city catalog was passed without filtering. A CPU-only diagnostic with the excluded-city filter produced a passing Auckland–Rotorua–Wellington plan. The independent baseline-audit artifact below preserves that correction separately from the immutable V3 result.

| Strategy | Closed-world task success | Open-world task success |
| --- | ---: | ---: |
| Deterministic OR-Tools, raw V3 | 3/3 | 2/3 |
| Direct structured LLM | 3/3 | 1/3 |
| Tool calling without solver | 3/3 | 2/3 |
| Hybrid LLM plus OR-Tools | 3/3 | 3/3 |

The 176-test result below includes the new excluded-city baseline regression. This V3 comparison remains descriptive, with only three tasks per condition and synthetic travel facts.

| Check | Result |
| --- | --- |
| Ruff on backend app, scripts, and tests | Passed |
| Mypy on backend app | Passed, 49 source files |
| Mypy on live runner | Passed, 1 source file |
| Mypy on baseline audit runner | Passed, 1 source file |
| Python bytecode compilation | Passed |
| Full backend suite | 176 passed, 3 skipped in 28.92 seconds |

## Offline deterministic-baseline audit

The audit runner from source `75a05122f35a37fae88e20380f7d47a9b18efed0` verified the V3 result SHA-256 `b5031353416e22b2f5d67791e2976777c213f68b5efd3f646b3d493941ec9de6` and the registered dataset hash before rerunning only the deterministic arms with request-excluded cities filtered. All six corrected solver runs passed, including all three open-world tasks. The audit recorded zero model calls, zero travel API calls, and USD `0` API spend. The original V3 JSON/CSV was not modified or reclassified.


## Gate C controlled correction retest

Source commit `1859a2efe5e77f27219f71c44bbcef7d781098b8` froze the Gate C correction runner, dataset and protocol amendments before live execution. The separate v2 artifact completed all 12 arms with 30/30 model calls carrying provider identifiers; no reserved or unknown cost remained. It is a controlled retest on previously exposed tasks, not a new independent sample.

| Check | Result |
| --- | --- |
| Focused backend tests | 43 passed |
| Full backend suite | 184 passed, 3 skipped |
| Ruff | Passed across backend app, scripts and tests |
| Mypy | Passed for 50 backend application files and the Gate C runner |
| Python bytecode compilation | Passed |
| Live-result secret/hidden-reasoning scan | Passed; no credential, authorization, or hidden-reasoning field was found |

The run used USD `0.040849` estimated DeepSeek API spend. No additional model call was made for validation. Billing remains token-price estimated rather than transaction-statement reconciled. The raw v2 artifact reports USD `0.139151` remaining against its USD `0.18` phase cap because it omits V1's earlier cost; the post-run audit and cumulative ledger correct this to USD `0.103460` without editing the raw file.
