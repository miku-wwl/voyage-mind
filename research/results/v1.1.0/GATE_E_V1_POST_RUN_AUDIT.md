# Gate E V1 Post-Run Audit

**Disposition:** `NO_GO_BEFORE_PROVIDER_CALL`  
**Protocol:** `voyagemind-v2.0-memory-multiagent-live-v1`  
**Source commit:** `bdd9683cabdd11026b067d43cab6704dd717240c`  
**Protocol SHA-256:** `a869cc14bae7cb1018dc39126c2add0177145387e35dedb89c2ef65f0ca708d1`

## What happened

The read-only DeepSeek API balance preflight returned HTTP 200 and confirmed the account passed the registered USD `0.50` equivalent cushion. PostgreSQL and the local embedding checksum were also available. The process-local Gate E settings selected `DEEPSEEK_API` and `deepseek-flash`.

The first memory arm then failed at the cost reservation guard. The reused `_create_run` helper in `run_live_planning_comparison.py` reads that module's default `settings` object. It therefore persisted the new `AgentRun` as `FIXTURE_MODEL` / `fixture-nz-travel-v1`, although the Gate E invocation itself had process-local DeepSeek settings. `reserve_model_call` rejected the fixture-provider run before creating a `ModelCallAttempt` or invoking the API.

The runner correctly stopped the batch and marked the remaining arms blocked. Its final aggregation then raised `AttributeError` while reading `.get()` from the first arm's null `decision_evaluation`. As a result, the raw runner file remains an in-progress crash snapshot; this reconstruction does not modify it.

## Reconciliation

| Evidence | Result |
| --- | ---: |
| Planned arms | 32 |
| Failed before provider call | 1 |
| Blocked | 31 |
| PostgreSQL `AgentRun` rows for the Gate E V1 batch | 1, provider `FIXTURE_MODEL`, status `failed` |
| PostgreSQL `ModelBudgetBatch` rows | 0 |
| PostgreSQL `ModelCallAttempt` rows | 0 |
| Provider requests / responses | 0 / 0 |
| Input / output tokens | 0 / 0 |
| Estimated / reserved / unknown DeepSeek usage | USD `0.000000` / `0.000000` / `0.000000` |
| Read-only balance postflight | Not run; no inference request was made |
| DeepSeek Workbench, console, top-up, or payment settings | Not accessed or changed |

The cumulative DeepSeek token-price estimate remains USD `0.200564`; remaining authorization under the existing USD `1` ceiling is USD `0.799436`. This is an application/database and provider-usage reconciliation, not a transaction-level billing statement.

## Preserved files

- `MEMORY_MULTIAGENT_DEEPSEEK_V1.json` is the immutable raw runner crash snapshot (SHA-256 `c21754fbe32c22da604cbb6a2811adde39ecb752c1016f15f7e180d53944d4f7`).
- `MEMORY_MULTIAGENT_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.json` is the separately hashed offline reconstruction (SHA-256 `986e22075ef1878acd64533b729ee26ef172504227a4450b9eb301475770fc1e`).
- `MEMORY_MULTIAGENT_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.csv` contains the 32 row-level arm dispositions (SHA-256 `329128cff48e145fa484d1ada1fd6802be83c8683e9bad00945a773c6b3d6482`).

## Corrective boundary

No DeepSeek task received a model response. A new preregistered version may use the same still-unexposed synthetic cases after the runner persists the process-local provider/model and makes stop-result aggregation null-safe. It must use a distinct batch ID and output paths, pass a fresh read-only preflight, retain the same USD `0.12` phase cap and zero-retry rule, and remain inside the existing cumulative USD `1` authorization. The V1 budget stop itself was not retried.
