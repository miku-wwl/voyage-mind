# Gate C v2 post-run audit

**Date:** 2026-12-07  
**Frozen source commit:** `1859a2efe5e77f27219f71c44bbcef7d781098b8`  
**Dataset:** `react-vs-plan-execute-v2` (`55234510916c00a505cc228c9ea1c502473a96982fdb828738e064deac066586`)  
**Batch:** `voyagemind-v2.0-deepseek-gate-c-v2`  
**Raw result SHA-256:** `628abfd70f191ca764dda5f35ec8b24e7f1221c6b8e40cea3160bfed03ed3a5e`  
**CSV SHA-256:** `01af2b4f9167526b7dd2ab703d52b4a7c39b75bf6c1c3b05a386efd3b97d66e7`

## Execution and findings

The controlled correction retest completed all 12 paired arms across the six previously exposed synthetic tasks. All 30 settled model calls have provider request and response identifiers; the run used 97,211 input and 9,727 output tokens. Estimated DeepSeek usage was USD `0.040849`; reserved and unknown usage were both USD `0`. The read-only balance preflight and postflight passed the registered cushion check; no balance amount was persisted, and no Workbench was accessed.

| Strategy | Task success | Model calls | Input tokens | Output tokens | Estimated cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| ReAct | 6/6 | 17 | 42,732 | 3,925 | USD 0.017537 |
| Plan-and-Execute | 6/6 | 13 | 54,479 | 5,802 | USD 0.023312 |

All six task-success pairs tied. Plan-and-Execute executed 28 structured plan steps and one revision across six arms; ReAct executed 22 of 27 requested tool calls, while Plan-and-Execute executed 24 of 28. Both strategies observed the registered injected tool failure on `open-north-discovery-05`. On this small exposed pilot, Plan-and-Execute cost USD `0.005775` more in aggregate (about 33% above ReAct) while both reached 6/6 task success. This is descriptive evidence only; it is not an independent replication and does not establish statistical superiority.

## Phase ledger correction

The raw V2 JSON is immutable. Its `remaining_phase_budget_usd` value of USD `0.139151` subtracted V2 usage from the USD `0.18` phase cap but omitted the already-spent V1 USD `0.035691`. The reconciled Gate C phase spend is V1 USD `0.035691` + V2 USD `0.040849` = USD `0.076540`; the correct remaining Gate C phase allowance is USD `0.103460`. Combined estimated DeepSeek research usage through Gate C is USD `0.195845`, leaving USD `0.804155` under the existing USD 1 cap. V2 actual spend remained below its USD `0.14` batch cap and total Gate C spend remained below the USD `0.18` phase cap.

The cumulative ledger now records both immutable Gate C runs and their result/CSV hashes. Billing is estimated from provider token usage; the balance endpoint does not provide a transaction-level billing statement.

## Research limitations

Gate C v1 remains a protocol-deviating pilot because the runner continued after a `ModelBudgetError`; two structured-output failures were caused by the original short string bounds. V2 prospectively corrected those bounds and stop behavior, but reused the same six tasks after prior exposure. Results are not pooled as independent samples. Travel observations were static or synthetic; no paid travel API or booking service was called.
