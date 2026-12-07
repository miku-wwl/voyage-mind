# Gate E V5 Post-Run Audit

**Disposition:** `PARTIAL_STOPPED_SUPERVISOR_RUNTIME_ERROR`  
**Protocol:** `voyagemind-v2.0-memory-multiagent-live-v5-supervisor-output-key`  
**Source commit:** `422df525dfd94f231534e7b2af334d5522262ce1`  
**Dataset/protocol SHA-256:** `35653d7e30de30e5a0aee2f887ec5ed75773ddc6f9db8d08b1e2c39d2ec92e5a`

## Outcome

V5 used the sole previously unexposed multi-agent case, `multiagent-queenstown-te-anau-02`. Its direct baseline and sequential-specialist arms completed and passed the registered task-success check. The supervisor arm made two identified model calls, then ended with `RuntimeError`; the parallel arm was blocked by the stop rule. No call was retried.

The first supervisor planner call used the corrected `worker_roles` prompt. The failure occurred during supervisor dispatch after two settled calls, but the runner did not preserve the dispatch raw output on this generic `RuntimeError` path. PostgreSQL retained only the error class, so the exact invalid dispatch condition cannot be determined from the preserved evidence. The output is therefore recorded as an observability-limited runtime failure; no inferred root cause is claimed.

The V5 case is now exposed and ineligible for another live call. All Gate E memory cases and both multi-agent cases have been exposed by V2–V5; no unexposed Gate E cases remain. The live Gate E phase stops here with partial evidence rather than replaying an exposed case.

## Reconciliation

| Evidence | Result |
| --- | ---: |
| Completed / failed / blocked arms | 2 / 1 / 1 |
| Provider calls | 6 |
| Provider request IDs / response IDs | 6 / 6 |
| Input / output tokens | 3,412 / 485 |
| PostgreSQL attempts / pending / unknown | 6 / 0 / 0 |
| PostgreSQL batch estimated / reserved / unknown cost | USD `0.001608` / `0.000000` / `0.000000` |
| V5 cap / remaining after run | USD `0.109909` / `0.108301` |
| Read-only API balance postflight | Available; amount not persisted |

V2–V5 together used USD `0.011699` of the original Gate E USD `0.120000` phase cap, leaving USD `0.108301` unused. Cumulative DeepSeek token-price estimate is USD `0.212263`; using the remaining Gate E allocation in full would reach USD `0.320564`, below the user's USD `1` limit. Reserved and unknown DeepSeek usage are zero. This is a token-price estimate, not a transaction-level provider statement.

No multi-agent comparison conclusion is supported: only the direct and sequential patterns completed on both synthetic tasks, while supervisor and parallel patterns lack completed two-case results. The V5 failure also exposes a raw-output persistence gap for generic exceptions after model response parsing.

## Preserved files

- `MEMORY_MULTIAGENT_DEEPSEEK_V5_SUPERVISOR_OUTPUT_KEY.json`: immutable partial live result; SHA-256 `0b8ad8a781bdbfa68c38613e3cb88d035f96075e6bfb7147dabc451731c854c8`.
- `MEMORY_MULTIAGENT_DEEPSEEK_V5_SUPERVISOR_OUTPUT_KEY.csv`: row-level export; SHA-256 `3a99a55b177ee79cc1826ea1ad0e3703f01db4db25a850232171d8adf3a657d8`.
- `DEEPSEEK_MODEL_USAGE_LEDGER.json`: records six identified calls, settled usage, and zero reserved/unknown cost.

No DeepSeek Workbench, account console, top-up, payment-setting change, paid travel API, cloud resource, or GPU run occurred.
