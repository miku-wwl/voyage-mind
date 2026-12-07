# VoyageMind v1.1.0–v2.0 Research Evidence

This folder preserves the authorized real-model Gate A attempts and later research evidence. The initial DeepSeek batches and both AWS Bedrock attempts remain `NO_GO`; a separate bounded DeepSeek Gate A v2 run passed all five registered acceptance checks. Gate B completed as a six-task synthetic pilot (20/24 passes). Gate C v1 and its controlled v2 correction retest are preserved separately; the v1 stop-rule deviation and v2 phase-remaining field correction are explicitly documented. Gate D v1 stopped after its first case on a runner serialization error; its two settled calls and partial database reconstruction are preserved, including the missing initial raw-output limitation. A separate correction retest is frozen for only the three uncalled cases. Later gates remain represented only where their artifacts state so; no offline result is presented as live-model evidence. Raw results and cumulative usage ledgers are retained below.

| File | Contents |
| --- | --- |
| `LIVE_TOOL_CALLING_GATE_A_V2.json` | Raw runner evidence from source commit `ccc06dd260896eb89adf3def52db269e6e975d68`; SHA-256 `255e72468c183f68ea3c1ff551c075d9f205095931e5595f149ded8e6e4dce2d`. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_INITIAL_NO_GO.json` | Initial DeepSeek run from source commit `6bc88893ade57bd7cdcaf38d3780ce9b1e0cd109`; SHA-256 `81e73663c015d5290027ac38e6312a9677dc3cee8bc1c19ed31bc6fa9d782fcd`. Five cases and 20 model calls completed, but the adapter did not retain a provider identifier. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_CORRECTION_NO_GO.json` | One bounded correction retest from source commit `cb997dff25d6816284e6ceed1d914c4888e03d90`; SHA-256 `68721bf5f5595ac29df4eb42ed83547fe4e8d74a62475887771bdf91868ec300`. Four cases passed; the infeasible-budget case reached its tool-call limit. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_V2.json` | Separate bounded Gate A pass from source commit `a812c9b42e31a4413fbecbad00d331518ee122f9`; SHA-256 `7221a60e8f51b8d0470c17bec50018333418d37f0a4497ea846b6862426285b1`. Five registered cases passed; one correctly returned infeasible. |
| `DEEPSEEK_MODEL_USAGE_LEDGER.json` | Sanitized cumulative DeepSeek usage ledger for Gates A–D, including the partial Gate D v1 batch and correction limits; provider transaction-level billing is not available from the balance endpoint. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V1.json` | Preserved first Gate B live execution from source commit `8042221af96ec1af2df079c54d990b117302dec2`; SHA-256 `2cd644654d7f05d067ad480f1b3a764ffb753eb8afb2fd5664fa3c1a5cb84642`. One deterministic arm passed; the first direct-plan response settled with known usage but failed structured parsing, so the batch stopped and 22 later arms were blocked. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V1.csv` | Row-level export for the first Gate B execution; SHA-256 `31e16bf9458862f44929a60dc119d0b5fd1de7d2d3fcb393226f5ee78727e4a1`. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V2.json` | Preserved JSON-mode correction run from source commit `f4daca51b7861c55d83b8fbc44634d9146c8848e`; SHA-256 `32032b90d94e5612a95470aa6f125e4df2a5dca239b2d4d9fc9a455e470b46a0`. Fourteen arms passed; one output exceeded the 500-character schema summary limit and stopped the batch, with nine later arms blocked. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V2.csv` | Row-level export for the JSON-mode correction run; SHA-256 `91b4c4d046073a3946665bd2c8cdb2f2084b2e852453c62576f44107ba012cf4`. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V3.json` | Complete schema-limit retest from source commit `a4dbcbb242d61913f04ee4ee1d8224346b08b25f`; SHA-256 `b5031353416e22b2f5d67791e2976777c213f68b5efd3f646b3d493941ec9de6`. All 24 arms completed: 20 passed and 4 failed. |
| `PLANNING_STRATEGY_PILOT_DEEPSEEK_V3.csv` | Row-level export for the complete Gate B run; SHA-256 `c57718650105929264530e7f37283b01421774cdd7847e70906e3080a27cafd8`. |
| `PLANNING_STRATEGY_PILOT_V3_SOLVER_BASELINE_AUDIT.json` | Reproducible CPU-only audit from source commit `75a05122f35a37fae88e20380f7d47a9b18efed0`; SHA-256 `3e8d0bdf057ea81c7c98995e7b2fac3e5ce83eedeabbe0c838c401150544e170`. Reapplies hard-excluded city filtering to all six deterministic arms; both information conditions pass 3/3. Zero model/API calls. |
| `GATE_B_CORRECTION_AMENDMENT.md` | Versioned JSON Output adapter correction protocol; preserves the initial attempt without changing the original six-task dataset. |
| `GATE_B_SCHEMA_LIMIT_AMENDMENT.md` | Records the measured summary-length failure and registers the 1,200-character schema correction before the complete V3 run. |
| `REACT_VS_PLAN_EXECUTE_DEEPSEEK_V1.json` / `.csv` | Preserved original Gate C live pilot; 12 arms, 30 calls, USD `0.035691`; protocol deviation is described in the correction amendment. |
| `REACT_VS_PLAN_EXECUTE_DEEPSEEK_V2.json` / `.csv` | Controlled Gate C correction retest from source commit `1859a2efe5e77f27219f71c44bbcef7d781098b8`; 12 arms, 6/6 success per strategy, 30 identified calls, USD `0.040849`. |
| `GATE_C_CORRECTION_AMENDMENT.md` / `GATE_C_LEDGER_RECONCILIATION_AMENDMENT.md` | Frozen pre-run correction and historical ledger reconciliation protocols. |
| `GATE_C_V2_POST_RUN_AUDIT.md` | Outcome, cost comparison, phase-ledger correction and limitations for the immutable v2 result. |
| `GATE_D_REFLECTION_PREREGISTRATION.md` | Original frozen four-task, USD `0.12` phase design and no-retry rules. |
| `REFLECTION_DEEPSEEK_V1.json` | Immutable in-progress snapshot from the Gate D v1 harness failure; preserved unchanged, with no task record written before failure. |
| `REFLECTION_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.json` / `.csv` | One task reconstructed from PostgreSQL after two settled calls; USD `0.001362`; both reflection arms passed after the shared first revision, but the initial raw output was not persisted. Partial evidence only. |
| `GATE_D_V1_POST_RUN_AUDIT.md` | Records the Decimal serialization failure, recovered costs/outcomes, missing initial output, and correction budget. |
| `GATE_D_CORRECTION_RETEST_V2_PREREGISTRATION.md` | Frozen correction protocol for only the three uncalled tasks; separate batch USD `0.04`, per-run USD `0.013`, zero retries. |
| `../../../backend/app/evaluation/datasets/reflection-repair-v1.json` / `reflection-repair-v2.json` | Original four-task synthetic dataset and separately hashed three-task correction dataset; v2 excludes the previously exposed case. |
| `../../../backend/scripts/run_live_reflection_correction_retest.py` | Runner for the committed correction retest; validates historical hashes, cost limits, settled database calls, provider IDs, and read-only API balance before model calls. |
| `../../../backend/app/evaluation/datasets/react-vs-plan-execute-v2.json` | Registered correction-ret-test dataset; SHA-256 `55234510916c00a505cc228c9ea1c502473a96982fdb828738e064deac066586`. |
| `../../../backend/app/evaluation/datasets/planning-strategy-pilot-v1.json` | Gate B registered synthetic pilot dataset; six paired tasks, three closed-world and three open-world. SHA-256 `7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833`. |
| `AWS_LEDGER_RESTORATION.json` | Records the exact restoration of the prior USD `0.005853` AWS `UNKNOWN` attempt from the committed ledger snapshot into the active database before any compatibility retest. |
| `MODEL_USAGE_LEDGER.json` | Sanitized PostgreSQL snapshot: one `UNKNOWN` attempt, USD `0.005853` held, no reported tokens. |
| `AWS_COST_EXPLORER_POST_GATE_A.json` | Sanitized Cost Explorer result for Amazon Bedrock on UTC 2026-12-06; USD `0.00` was returned, billing remains pending because of reporting lag. |
| `LIVE_TOOL_CALLING_GATE_A_AWS_CORRECTION_NO_GO.json` | Raw bounded AWS schema-correction retest from source commit `7a05e7bab5a29edcfa8749991c7e55ba3f06539a`; it stopped on the first `ValidationException`. SHA-256 `fbbc4f9a5c67dec4e2585865a378b06ccf24f1f40dec1c8dea86cc7721c9d733`. |
| `AWS_MODEL_USAGE_LEDGER_AFTER_CORRECTION.json` | Sanitized cumulative AWS batch snapshot after both attempts: USD `0.011583` unknown, with no provider-reported tokens or settled model usage. |
| `AWS_COST_EXPLORER_FINAL.json` | Final already-executed Cost Explorer result for UTC 2026-12-06 and 2026-12-07; both estimated daily values are USD `0.00`, not final billing reconciliation. |
| `CPU_POLICY_LEARNING_PILOT.json` | Fresh CPU-only LinUCB pilot and raw VoyageMind simulated-execution trajectories from source commit `c5853715ee1ac872c048fa893dd17356c1032417`; SHA-256 `0cda57cdea352d72a86aac347da272e84e67666866f226ce95e6d5764143c5e5`. |
| `AGENT_LIGHTNING_NATIVE_ROLLOUT_INITIAL.json` | Initial successful Agent Lightning 1.0.3 WSL local rollout from source commit `367bce5e3a3f9a7e76fa301a2d1f8e1837ebf05c`; SHA-256 `9fb1c03d1eddaf8081b87a20bffb74ee8d5c027a8901051646020596f844b8a6`. Five events and reward `0.8889`; the subsequent controller cleanup emitted a warning. |
| `AGENT_LIGHTNING_NATIVE_ROLLOUT.json` | Same-condition cleanup-order retry from source commit `736a3560532e5ff08381f1842623b2ae5d9f6698`; SHA-256 `678c1425b0c9c9077c061d6afa00c3c558dc57346c0b48b630c1f05809bad8a0`. Five events, reward `0.8889`, clean controller shutdown; this retry is not an independent sample. |
| `VALIDATION_RESULTS.md` | Offline lint, type-check, focused test, and full PostgreSQL test results for the follow-up adapter correction. |
| `SHA256SUMS.txt` | SHA-256 checksums for these evidence files. |

The bundle contains no provider credentials, account identifiers, model hidden reasoning, or travel-provider data. The request data are synthetic and authored by the project. The raw run must remain unchanged; later fixes and attempts receive separate source and result versions.

## Initial DeepSeek Gate A run

The first five-case DeepSeek run is preserved as a separate `NO_GO` bundle. It recorded 20 successful provider responses, 31,108 input tokens, 6,171 output tokens, 23 simulated tool executions, USD `0.016747` estimated usage, and USD `0` reserved or unknown cost. All task-level checks passed except the requirement to record one provider-issued identifier for every model response; no identifier was persisted. The run is a measurement-instrumentation failure, not a passing Gate A result. Its API balance preflight and postflight both reported an available nonzero balance, and their snapshots were unchanged; this is not a provider billing statement.

The adapter correction retest is preserved separately and does not replace the initial run. Four cases passed, while `toolcall-smoke-infeasible-05` failed after the agent exhausted its eight tool calls without returning a candidate for deterministic infeasibility checking. Across both runs, the database ledger records 40 settled attempts, 66,835 input tokens, 12,130 output tokens, USD `0.034627` estimated usage, and USD `0` reserved or unknown cost. The cumulative campaign cap is USD `0.25`; remaining capacity is USD `0.215373`. This is a model behavior `NO_GO`; no downstream paid DeepSeek study started.

## DeepSeek Gate A v2

The separately versioned v2 Gate A run preserves the original five registered task cases and fixes the tool-limit finalization defect. All five acceptance checks passed: four planning/recovery tasks completed and the deliberately infeasible budget task was correctly returned without an itinerary. The run recorded 20 model attempts, 20 request IDs and 20 response IDs, 31,626 input tokens, 6,052 output tokens, 23 synthetic tool executions, estimated cost USD `0.016758`, and zero reserved or unknown cost. Raw evidence SHA-256 is `7221a60e8f51b8d0470c17bec50018333418d37f0a4497ea846b6862426285b1`.

The cumulative Gate A campaign now records 60 attempts, 98,461 input tokens, 18,182 output tokens, and estimated cost USD `0.051385` against the original USD `0.25` cap. USD `0.198615` remains in that Gate A batch. This is provider-token-price estimation, not a transaction-level billing statement.

## Gate B registration

The new `planning-strategy-pilot-v1` preregistration defines four independent arms: deterministic OR-Tools, direct structured LLM, tool calling without solver, and hybrid LLM plus OR-Tools. Three closed-world tasks give each arm the same finite facts; three open-world tasks give the direct model only the request and allow the other model arms to query only local static or synthetic tools. The open-world deterministic baseline is labeled `FULL_STATIC_CATALOG_ORACLE`. Feasible labels include independent validator-passing witnesses; infeasible labels include a registered budget lower-bound proof. The six-task dataset remains `REGISTERED_NOT_EXECUTED` until the live runner begins.

## Gate B initial live execution

The initial execution stopped under the registered no-retry rule after the first direct-plan model response returned no parsed proposal. The deterministic arm passed; 22 subsequent arms were blocked. The response had one request ID and one response ID, 2,178 input tokens and 385 output tokens, and settled estimated usage USD `0.001116`; reserved and unknown costs are both zero. The API balance check remained above its two-times-batch-cap gate after execution. The prior adapter did not persist the visible response or the parsing exception detail, so the exact parse cause is not established; the correction protocol records this evidence gap rather than substituting a cause. See the amendment and immutable raw result above.

## Gate B JSON-mode correction run

The separately labeled JSON-mode run completed 15/24 arms: 14 passed and one failed, so nine later arms were blocked. It recorded 21/21 request and response IDs, 60,799 input tokens, 5,452 output tokens, and USD `0.024793` estimated usage. No usage is pending or unknown. The failed response's sanitized visible JSON exceeded the old 500-character summary limit by 43 characters; offline schema validation and the independent task evaluator both accept that same unmodified response under the prospectively amended 1,200-character maximum, with zero hard-constraint violations. The V2 result remains a failed arm and is not reclassified. A new schema-limit amendment precedes the next run; Gate B cumulative database usage is USD `0.025909` with USD `0.224091` remaining under the same USD `0.25` cap.

## Gate B complete schema-limit retest

The V3 run completed all 24 arms, recording 20 task passes and four failures. It used 42 model calls with 42 request IDs and 42 response IDs, 99,085 input tokens, 10,224 output tokens, and USD `0.042011` estimated cost. The batch-wide database total across V1–V3 is USD `0.067920`, with zero reserved or unknown cost and USD `0.182080` remaining under the USD `0.25` cap. The read-only postflight balance remained above the safety threshold; no balance amount or credential was persisted.

| Strategy | Closed-world | Open-world | Model calls | Estimated API cost |
| --- | ---: | ---: | ---: | ---: |
| Deterministic OR-Tools | 3/3 | 2/3 in raw V3; 3/3 after offline exclusion-filter audit | 0 | USD 0.000000 |
| Direct structured LLM | 3/3 | 1/3 | 6 | USD 0.004525 |
| Tool calling without solver | 3/3 | 2/3 | 19 | USD 0.019474 |
| Hybrid LLM plus OR-Tools | 3/3 | 3/3 | 17 | USD 0.018012 |

On the three closed-world tasks, all four arms tied at 3/3. On the three open-world tasks, Hybrid passed all three; Direct passed one, and tool-only passed two. Paired comparisons are descriptive only: Hybrid had two wins and one tie over Direct, and one win and two ties over tool-only. Two direct open-world outputs and one tool-only open-world output returned `INSUFFICIENT_DATA` against registered tasks; their unknown-information labels were preserved. The raw V3 run also exposed a deterministic-baseline bug: the open North Island solver arm included excluded Taupō. The separate offline baseline audit reapplies the registered request exclusions before solving and records 3/3 open-world deterministic successes; it makes zero model/API calls and leaves the immutable raw result unchanged. The six-task sample and synthetic travel facts do not support statistical significance or real-world feasibility claims.

## AWS Bedrock Gate A correction retest

One bounded retest ran after restoring the original AWS unknown-cost hold and committing the adapter schema correction. It returned `ValidationException` on `toolcall-smoke-destination-01` before a model response or tool execution. The other four cases were blocked, and no additional AWS inference request is planned under this Gate A registration. Across the original and correction attempts, two calls have unknown usage totaling USD `0.011583`; neither has provider-reported token counts, and no inference cost has settled in the application ledger. The final Cost Explorer query showed estimated USD `0.00` for each of UTC 2026-12-06 and 2026-12-07, which does not reconcile either unknown request. Four Cost Explorer requests cost an estimated USD `0.04`; cumulative conservative AWS estimated spend is USD `0.051583`, with final billing still pending. See the correction result and cumulative ledger above.

## CPU contextual policy-learning pilot

The separately preregistered CPU pilot freshly executed 26 scorable public TRAIN tasks as online LinUCB episodes and 26 scorable public DEVELOPMENT tasks through four frozen routers. A two-action simulator oracle separately executed both available offline strategies on each DEVELOPMENT task. The raw artifact contains 182 logical rollouts plus 14 explicit replanning executions (196 strategy executions total), with source SHA `c5853715ee1ac872c048fa893dd17356c1032417` and dataset SHA `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d`.

LinUCB selected the deterministic solver for all 26 TRAIN tasks, so no exploration decision was observed and the fixture arm received no training reward. All four DEVELOPMENT routers also selected the deterministic solver for all 26 tasks and achieved 26/26 success, mean reward `1.0`, zero hard-constraint violations, and zero simulator pseudo-regret. These are newly executed simulator results, not live-model or real-travel evidence. The small public split and absent exploration provide no evidence of policy improvement. No model or travel API was called; this pilot cost USD `0.00` in API/model spend. See the [registered protocol and results](../../docs/research/v2.0-cpu-policy-learning-pilot.md) and [Agent Lightning feasibility assessment](../../docs/research/v2.0-agent-lightning-feasibility.md).

## Agent Lightning native CPU rollout

Agent Lightning `1.0.3` was run in an isolated WSL Python `3.12.3` environment using its actual local API Gateway and local Rollout Controller. A deterministic VoyageMind OR-Tools worker completed a synthetic Queenstown task and stored `voyagemind_task_started`, `tool_call`, `tool_result`, `observation`, and `reward` events. The initial rollout and one controller-cleanup retry both reached `succeeded`, recorded exactly five events, and produced reward `0.8889`; each used one offline solver action and zero model calls. The second run has `controller_shutdown=CLEAN`; the retry exists solely because the initial runner closed its API client before its final controller reconciliation, and is not an independent result. Both raw artifacts are retained above.

The rollout used `is_train=false` and is explicitly not training-eligible. There was no `model_request` event, model proxy call, native optimizer, trainer, model-weight update, real travel endpoint, or durable AGL storage. This demonstrates native local rollout/event integration with the deterministic VoyageMind solver, not Agent Lightning RL training or live-agent quality. See the [preregistered probe and limitations](../../docs/research/v2.0-agent-lightning-feasibility.md).
