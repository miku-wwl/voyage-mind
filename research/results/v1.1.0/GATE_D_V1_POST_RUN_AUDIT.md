# Gate D v1 post-run audit

**Batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v1`
**Source:** `663b7a3c4d2db5501b29f6ba2dae9b9d39dc80ea`
**Dataset SHA-256:** `d48ccdfb8aa745f7a2e9230e08364c0c8e2b88edaccbbf9311db72065334f728`

## Outcome and stop

The preregistered batch stopped after its first synthetic case. Two official DeepSeek API calls settled: one initial proposal and one first-round revision. PostgreSQL records USD `0.001362` estimated cost, 2,719 input tokens, 455 output tokens, two request IDs and two response IDs, with USD `0` reserved and USD `0` unknown. No retry or further model call was made. The batch stopped because `main()` placed `Decimal` values from its budget-total calculation directly into a JSON payload; the next progress write raised `TypeError: Object of type Decimal is not JSON serializable`.

The first case's `AgentRun.final_result_json` and call ledger were recoverable from the local PostgreSQL database. The No Reflection seeded candidate failed the independent validator; the One Reflection Round and Bounded Multiple Reflection arms both passed after the shared first revision. The raw initial model output and pre-mutation base candidate were not persisted by the database and are explicitly unavailable. Therefore this is one partially recovered case, not a complete three-arm raw-output record and not a completed Gate D study.

## Preserved evidence

- The original in-progress runner snapshot remains unchanged: `REFLECTION_DEEPSEEK_V1.json`, SHA-256 `bf5fdd59e24a37b73825b1057e7bbbe4c405568c86506dd2adea000d50157f81`.
- The database reconstruction is `REFLECTION_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.json`, SHA-256 `3dc4928298ed03390e77c54af590066e4670832e31602dc685b4b484906304e6`.
- Row export is `REFLECTION_DEEPSEEK_V1_PARTIAL_RECONSTRUCTION.csv`, SHA-256 `9b49946c56c3734b0860b6ca4b4316c9b98913667310fc60eb7ca241f3f56697`.
- The cumulative DeepSeek ledger includes these two settled calls and conservatively keeps the full USD `0.08` first-batch cap within the USD `0.12` Gate D phase authorization.

The model was called through `https://api.deepseek.com` only. No Workbench, top-up, payment setting, AWS inference, travel service, or persistent cloud resource was used. No provider transaction-level billing statement is available; cost is estimated from token usage.

## Corrective action

The source runner must stringify budget totals before writing JSON. The original failed batch will remain closed. Any continuation must be separately preregistered, use only the three uncalled registered cases, use a new batch ID and immutable artifacts, enforce a USD `0.04` second-batch cap and a USD `0.013` per-run cap, and stop on the first integrity/provider/budget issue. Together with the original USD `0.08` batch cap, the total Gate D cap remains USD `0.12`.
