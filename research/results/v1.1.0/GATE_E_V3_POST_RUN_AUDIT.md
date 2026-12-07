# Gate E V3 Post-Run Audit

**Disposition:** `PARTIAL_STOPPED_MODEL_OUTPUT_SCHEMA`  
**Protocol:** `voyagemind-v2.0-memory-multiagent-live-v3-uncalled-cases`  
**Source commit:** `3aadf034eac74ffb0d27e6a3d41405e418f3f5e5`  
**Dataset/protocol SHA-256:** `39e5c426128c4a67b03ad40883e6ceabb425e453c777e4a056766be206a9796f`

## Outcome

V3 used only unexposed cases. It completed three decisions in `current-request-transport-override-02`, then stopped on the `EMBEDDING_MEMORY` response because its valid JSON `summary` contained 521 characters against the registered 500-character schema limit. The run was not retried. The remaining 20 arms were blocked, including the other memory case and all multi-agent cases.

This is the same output-schema failure class seen in V2, on a distinct task. The affected V3 case is now excluded from any future live calls. The repeated failure supports a prompt-format correction: a later registration may only use the final unexposed memory case and the two uncalled multi-agent cases, and must explicitly request a shorter summary while retaining the 500-character schema. It must not replay any V2/V3 exposed case or request.

## Reconciliation

| Evidence | Result |
| --- | ---: |
| Completed decisions / failed schema arm / blocked arms | 3 / 1 / 20 |
| Provider calls | 4 |
| Provider request IDs / response IDs | 4 / 4 |
| Input / output tokens | 3,892 / 565 |
| PostgreSQL attempts / pending / unknown | 4 / 0 / 0 |
| PostgreSQL batch estimated / reserved / unknown cost | USD `0.001848` / `0.000000` / `0.000000` |
| V3 cap / remaining after run | USD `0.118051` / `0.116203` |
| Read-only API balance postflight | Available; amount not persisted |

The original Gate E phase cap remains USD `0.120000`. V2 and V3 together used USD `0.003797`, leaving USD `0.116203` for any separately registered, unexposed-case continuation. Cumulative DeepSeek token-price estimate is USD `0.204361`; the maximum if the remaining Gate E phase allocation is fully used is USD `0.320564`, below the user's USD `1` limit. No pending or unknown DeepSeek usage was found. These are token-price estimates and API availability checks, not a transaction-level billing statement.

No multi-agent live calls occurred. The run does not establish memory or multi-agent comparative performance.

## Preserved files

- `MEMORY_MULTIAGENT_DEEPSEEK_V3_UNCALLED_CASES.json`: immutable partial live result; SHA-256 `cd8cd17d32f1e526f9300d2aea89976193335e7d24c73dd3e72790bccdd7e2ad`.
- `MEMORY_MULTIAGENT_DEEPSEEK_V3_UNCALLED_CASES.csv`: row-level export; SHA-256 `2a2c3e23c2295fcd1707e95b1707186a9ce4b36105245ba5fccdd661d8382175`.
- `DEEPSEEK_MODEL_USAGE_LEDGER.json`: records four identified calls, settled usage, and zero reserved/unknown cost.

No DeepSeek Workbench or account console was accessed; no top-up, payment-setting change, paid travel API, cloud resource, or GPU run occurred.
