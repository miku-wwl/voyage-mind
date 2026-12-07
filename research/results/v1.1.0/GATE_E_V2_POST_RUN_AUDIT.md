# Gate E V2 Post-Run Audit

**Disposition:** `PARTIAL_STOPPED_MODEL_OUTPUT_SCHEMA`

**Protocol:** `voyagemind-v2.0-memory-multiagent-live-v2`

**Source commit:** `816f5e15a3b7f0cbdba8265f63f60f27359178ea`

**Dataset/protocol SHA-256:** `cdc6b76e89b0f2b2546cfb6c5fefc0d8bd1fc426578684586e8240b52f58fbd4`

## Outcome

The corrected runner persisted the process-local `DEEPSEEK_API` provider and `deepseek-flash` model. Three memory decisions completed for the first synthetic case. The fourth response, for `EMBEDDING_MEMORY`, was valid JSON but failed the registered `MemoryAgentDecision` schema because `summary` was 510 characters against the 500-character limit. The runner stopped immediately and did not retry. The other 28 planned arms are blocked in this V2 result; Gate E's supervisor, sequential, and parallel live comparisons have not run.

This is an observed model output/schema-limit failure, not a provider or budget failure. The V1 artifact remains unchanged, and V2 does not reclassify or overwrite any prior result.

## Reconciliation

| Evidence | Result |
| --- | ---: |
| Completed memory decisions | 3 |
| Failed schema arm | 1 |
| Blocked arms | 28 |
| Provider model calls | 4 |
| Provider request IDs / response IDs | 4 / 4 |
| Input / output tokens | 4,072 / 604 |
| PostgreSQL attempts / pending / unknown | 4 / 0 / 0 |
| Batch estimated / reserved / unknown cost | USD `0.001949` / `0.000000` / `0.000000` |
| Postflight read-only balance check | Available; amount not persisted |
| DeepSeek Workbench, console, top-up, payment settings | Not accessed or changed |

The batch remains below its USD `0.12` cap. Its unused registered cap is USD `0.118051`. Cumulative DeepSeek token-price estimate is USD `0.202513`, leaving USD `0.797487` under the user's USD `1` ceiling. These are token-usage estimates and API availability snapshots, not a transaction-level billing statement.

## Preserved files

- `MEMORY_MULTIAGENT_DEEPSEEK_V2.json` is the immutable partial live result (SHA-256 `e80ab202f38171b86d9fce20a378e73751d2dbcb682a86758ea209a23dc588ca`).
- `MEMORY_MULTIAGENT_DEEPSEEK_V2.csv` is its row-level export (SHA-256 `7f9ffc5fe7502bb97257476a742b2026e0b1a72cf9722646b3075c637b310d8e`).
- `DEEPSEEK_MODEL_USAGE_LEDGER.json` records the settled four calls and zero outstanding or unknown usage.

## Correction boundary

The failed arm and entire `semantic-green-spaces-01` case are excluded from any further Gate E live calls. The remaining two memory cases and both multi-agent cases have not received live model responses. A separate V3 registration may use only those unexposed cases, with the remaining USD `0.118051` of the original Gate E phase cap. It must preserve the failed V2 arm and zero-retry rule.
