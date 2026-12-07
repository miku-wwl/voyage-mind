# Gate C v2 — controlled correction retest amendment

**Date:** 2026-12-07
**Prior result:** `REACT_VS_PLAN_EXECUTE_DEEPSEEK_V1.json`
**Prior result SHA-256:** `4a6133feaa41dcba596ff5863af3d82681ad69c7df0a3566faf4773e60d0c6ef`
**New dataset:** `react-vs-plan-execute-v2`
**New dataset SHA-256:** `55234510916c00a505cc228c9ea1c502473a96982fdb828738e064deac066586`
**New batch:** `voyagemind-v2.0-deepseek-gate-c-v2`
**Status:** Preregistered correction retest; no new calls until its source is committed

## Why a correction retest is needed

Gate C v1 preserved all 12 arm records and estimated USD `0.035691` usage, with 30 model calls, 30 request IDs, 30 response IDs, 82,910 input tokens, 9,001 output tokens, and zero reserved or unknown cost. Its raw JSON is immutable. The descriptive paired outcomes were ReAct 4/6 and Plan-and-Execute 3/6, with 2 ReAct wins, 1 Plan-and-Execute win, and 3 ties; these counts include three Plan-and-Execute arms without a validator-scored final proposal.

Post-run audit found two Plan-and-Execute responses failed the initial Pydantic parser only because the user-facing `summary` and `revision_reason` exceeded schema bounds of 400 and 300 characters. Offline validation of the preserved visible responses confirmed those exact length failures; the raw v1 results remain failures and are not reparsed or rescored. A third arm hit `ModelBudgetError` while reserving its final-plan request. The v1 runner failed to stop the batch at that reservation failure, despite the preregistered stop rule, and proceeded to the last Plan-and-Execute arm. This is a documented protocol deviation; v1 is not treated as a fully compliant comparison.

## Frozen v2 corrections

- Increase the concise, user-facing Plan `summary` bound to 1,200 characters and `revision_reason` to 1,000 characters. Tool output, expected-output, dependency, completion, and status rules remain unchanged.
- Treat every `ModelBudgetError` as `BUDGET_EXHAUSTED` and immediately stop the paid batch. No provider retry is allowed.
- Use the same six paired Gate B tasks, same information boundaries, same local/synthetic tool registry, same four-call limit, same independent evaluator, and alternating strategy order. Gate B and Gate C v1 task exposure is disclosed; v2 is a correction retest, not an independent sample.
- Use the same DeepSeek model and peak price card. Per-run reservation cap is USD `0.025000`; the new batch cap is USD `0.140000`.
- Gate C's cumulative phase cap remains USD `0.180000`. V1 has already spent an estimated USD `0.035691`, leaving USD `0.144309`; v2 reserves at most USD `0.140000`, leaving USD `0.004309` phase headroom.
- Prior cumulative DeepSeek estimated usage is USD `0.154996` including Gate C v1. The maximum cumulative estimate after the v2 cap is USD `0.294996`, below the user-authorized USD `1.00` existing-balance limit. No top-up, AWS call, paid travel service, or persistent resource is permitted.
- V2 has a new dataset hash, source commit, batch ID, and output path. Do not overwrite, combine, or relabel v1. Report v1 as protocol-deviating pilot evidence and v2 as a separate correction retest.

The correction may still stop early if any provider usage is unknown/pending, a reservation fails, the cumulative batch cap is reached, or an integrity check fails. Settled model/schema failures remain visible, are not retried, and do not themselves trigger a second model call.
