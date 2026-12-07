# Gate C preflight amendment — historical DeepSeek ledger reconciliation

**Amendment date:** 2026-12-07
**Related protocol:** `GATE_C_PREREGISTRATION.md`
**Status:** Frozen before any Gate C balance-endpoint or model request

## Observed preflight condition

The first runner invocation lacked non-secret provider settings in its process and failed before any API request. After supplying the registered settings for that process only, the runner reached PostgreSQL and found that active database batch totals did not equal the cumulative committed DeepSeek campaign ledger. It stopped before calling the DeepSeek balance endpoint or starting any model request.

Read-only inspection showed active PostgreSQL retains Gate A v2 (20 attempts, USD `0.016758`) and Gate B (64 attempts, USD `0.067920`), but not the earlier two Gate A attempts. The cumulative ledger reports USD `0.119305`; the difference, USD `0.034627`, equals the two separately recorded earlier Gate A results (USD `0.016747` + USD `0.017880`).

## Frozen reconciliation rule

The Gate C runner may proceed only if it verifies all six preserved Gate A/Gate B result JSON files against their committed SHA-256 values, their settled cost totals against the committed ledger summaries, the active Gate A v2/PostgreSQL tokens and estimate against exactly one verified Gate A run, and the active Gate B/PostgreSQL totals against its verified result set. All committed and active rows must show zero reserved and zero unknown cost; no unregistered DeepSeek batch IDs may exist in active attempt history. The only permitted active-database gap is the USD `0.034627` attributable to the two hash-verified earlier Gate A result files. The full cumulative USD `0.119305` remains counted against the USD 1 authorization before reserving Gate C's USD `0.180000` cap.

This reconciliation does not alter, delete, or relabel any historical result and does not reduce cumulative spend. It adds no budget, does not change the Gate C dataset or primary metric, and creates no cloud or local persistent resource. If any artifact hash, token/cost value, status, batch ID, or gap fails this exact reconciliation, Gate C remains blocked.
