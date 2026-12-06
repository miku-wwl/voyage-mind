# VoyageMind v1.1.0 Live Gate A v2 Evidence

This folder preserves the first authorized real-model attempt. Gate A returned `NO_GO` after a Bedrock `ValidationException` on the first synthetic case. The other four registered cases were blocked by the runner's stop-on-unknown-cost rule.

| File | Contents |
| --- | --- |
| `LIVE_TOOL_CALLING_GATE_A_V2.json` | Raw runner evidence from source commit `ccc06dd260896eb89adf3def52db269e6e975d68`; SHA-256 `255e72468c183f68ea3c1ff551c075d9f205095931e5595f149ded8e6e4dce2d`. |
| `MODEL_USAGE_LEDGER.json` | Sanitized PostgreSQL snapshot: one `UNKNOWN` attempt, USD `0.005853` held, no reported tokens. |
| `AWS_COST_EXPLORER_POST_GATE_A.json` | Sanitized Cost Explorer result for Amazon Bedrock on UTC 2026-12-06; USD `0.00` was returned, billing remains pending because of reporting lag. |
| `VALIDATION_RESULTS.md` | Offline lint, type-check, focused test, and full PostgreSQL test results for the follow-up adapter correction. |
| `SHA256SUMS.txt` | SHA-256 checksums for these evidence files. |

The bundle contains no provider credentials, account identifiers, model hidden reasoning, or travel-provider data. The request data are synthetic and authored by the project. The raw run must remain unchanged; later fixes and attempts receive separate source and result versions.
