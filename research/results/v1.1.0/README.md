# VoyageMind v1.1.0 Live Gate A v2 Evidence

This folder preserves the first authorized real-model attempt. Gate A returned `NO_GO` after a Bedrock `ValidationException` on the first synthetic case. The other four registered cases were blocked by the runner's stop-on-unknown-cost rule.

| File | Contents |
| --- | --- |
| `LIVE_TOOL_CALLING_GATE_A_V2.json` | Raw runner evidence from source commit `ccc06dd260896eb89adf3def52db269e6e975d68`; SHA-256 `255e72468c183f68ea3c1ff551c075d9f205095931e5595f149ded8e6e4dce2d`. |
| `LIVE_TOOL_CALLING_GATE_A_DEEPSEEK_INITIAL_NO_GO.json` | Initial DeepSeek run from source commit `6bc88893ade57bd7cdcaf38d3780ce9b1e0cd109`; SHA-256 `81e73663c015d5290027ac38e6312a9677dc3cee8bc1c19ed31bc6fa9d782fcd`. Five cases and 20 model calls completed, but the adapter did not retain a provider identifier. |
| `MODEL_USAGE_LEDGER.json` | Sanitized PostgreSQL snapshot: one `UNKNOWN` attempt, USD `0.005853` held, no reported tokens. |
| `AWS_COST_EXPLORER_POST_GATE_A.json` | Sanitized Cost Explorer result for Amazon Bedrock on UTC 2026-12-06; USD `0.00` was returned, billing remains pending because of reporting lag. |
| `VALIDATION_RESULTS.md` | Offline lint, type-check, focused test, and full PostgreSQL test results for the follow-up adapter correction. |
| `SHA256SUMS.txt` | SHA-256 checksums for these evidence files. |

The bundle contains no provider credentials, account identifiers, model hidden reasoning, or travel-provider data. The request data are synthetic and authored by the project. The raw run must remain unchanged; later fixes and attempts receive separate source and result versions.

## Initial DeepSeek Gate A run

The first five-case DeepSeek run is preserved as a separate `NO_GO` bundle. It recorded 20 successful provider responses, 31,108 input tokens, 6,171 output tokens, 23 simulated tool executions, USD `0.016747` estimated usage, and USD `0` reserved or unknown cost. All task-level checks passed except the requirement to record one provider-issued identifier for every model response; no identifier was persisted. The run is a measurement-instrumentation failure, not a passing Gate A result. Its API balance preflight and postflight both reported an available nonzero balance, and their snapshots were unchanged; this is not a provider billing statement.

The adapter correction and any bounded retest are recorded separately, use the same cumulative DeepSeek budget batch, and do not replace this initial result.
