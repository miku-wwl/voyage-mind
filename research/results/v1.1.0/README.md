# VoyageMind v1.1.0 Live Gate A v2 Evidence

This folder preserves the first authorized real-model attempt. Gate A returned `NO_GO` after a Bedrock `ValidationException` on the first synthetic case. The other four registered cases were blocked by the runner's stop-on-unknown-cost rule.

| File | Contents |
| --- | --- |
| `LIVE_TOOL_CALLING_GATE_A_V2.json` | Raw runner evidence from source commit `ccc06dd260896eb89adf3def52db269e6e975d68`; SHA-256 `255e72468c183f68ea3c1ff551c075d9f205095931e5595f149ded8e6e4dce2d`. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_INITIAL_NO_GO.json` | Initial DeepSeek run from source commit `6bc88893ade57bd7cdcaf38d3780ce9b1e0cd109`; SHA-256 `81e73663c015d5290027ac38e6312a9677dc3cee8bc1c19ed31bc6fa9d782fcd`. Five cases and 20 model calls completed, but the adapter did not retain a provider identifier. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_CORRECTION_NO_GO.json` | One bounded correction retest from source commit `cb997dff25d6816284e6ceed1d914c4888e03d90`; SHA-256 `68721bf5f5595ac29df4eb42ed83547fe4e8d74a62475887771bdf91868ec300`. Four cases passed; the infeasible-budget case reached its tool-call limit. |
| `DEEPSEEK_MODEL_USAGE_LEDGER.json` | Sanitized cumulative PostgreSQL token/cost summary for both DeepSeek batches; provider transaction-level billing is not available from the balance endpoint. |
| `AWS_LEDGER_RESTORATION.json` | Records the exact restoration of the prior USD `0.005853` AWS `UNKNOWN` attempt from the committed ledger snapshot into the active database before any compatibility retest. |
| `MODEL_USAGE_LEDGER.json` | Sanitized PostgreSQL snapshot: one `UNKNOWN` attempt, USD `0.005853` held, no reported tokens. |
| `AWS_COST_EXPLORER_POST_GATE_A.json` | Sanitized Cost Explorer result for Amazon Bedrock on UTC 2026-12-06; USD `0.00` was returned, billing remains pending because of reporting lag. |
| `VALIDATION_RESULTS.md` | Offline lint, type-check, focused test, and full PostgreSQL test results for the follow-up adapter correction. |
| `SHA256SUMS.txt` | SHA-256 checksums for these evidence files. |

The bundle contains no provider credentials, account identifiers, model hidden reasoning, or travel-provider data. The request data are synthetic and authored by the project. The raw run must remain unchanged; later fixes and attempts receive separate source and result versions.

## Initial DeepSeek Gate A run

The first five-case DeepSeek run is preserved as a separate `NO_GO` bundle. It recorded 20 successful provider responses, 31,108 input tokens, 6,171 output tokens, 23 simulated tool executions, USD `0.016747` estimated usage, and USD `0` reserved or unknown cost. All task-level checks passed except the requirement to record one provider-issued identifier for every model response; no identifier was persisted. The run is a measurement-instrumentation failure, not a passing Gate A result. Its API balance preflight and postflight both reported an available nonzero balance, and their snapshots were unchanged; this is not a provider billing statement.

The adapter correction retest is preserved separately and does not replace the initial run. Four cases passed, while `toolcall-smoke-infeasible-05` failed after the agent exhausted its eight tool calls without returning a candidate for deterministic infeasibility checking. Across both runs, the database ledger records 40 settled attempts, 66,835 input tokens, 12,130 output tokens, USD `0.034627` estimated usage, and USD `0` reserved or unknown cost. The cumulative campaign cap is USD `0.25`; remaining capacity is USD `0.215373`. This is a model behavior `NO_GO`; no downstream paid DeepSeek study started.
