# Gate D correction v2 post-run audit

**Batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v2`
**Source:** `c449802`
**Dataset SHA-256:** `1c179a5a35afc5b62c2dd4fa880c42ef3937615f12ab6e58eda59459ac855c94`

## Outcome and stop

The batch stopped after one initial proposal for `reflection-required-stop-02`. The call settled with 1,205 input tokens, 241 output tokens, estimated cost USD `0.000651`, and one provider request ID plus one response ID. PostgreSQL matched the result, with USD `0` reserved and USD `0` unknown. The official read-only balance endpoint reported the account available both before and after; the required preflight cushion was USD `0.08`, and no balance amount was stored. No retry or additional model call was made. Cases 03 and 04 were blocked.

The initial candidate passed the independent validator and selected `wanaka`, `wanaka`, `queenstown`. The registered mutation changed day 2 from `wanaka` to `dunedin`, but day 1 still included the required Wānaka stop. The mutation applied mechanically but did not create a validator failure. The runner reported `SEEDED_ERROR_NOT_DETECTED` and stopped under the preregistered integrity rule. No reflection round was executed, so this batch provides no reflection comparison.

## Preserved evidence and cost

- Raw result: `REFLECTION_DEEPSEEK_V2.json`, SHA-256 `83f4fa4614c173324f5f374fe7e7071380bc6b3d58cf916175f6b35c75b44a42`.
- Row export: `REFLECTION_DEEPSEEK_V2.csv`, SHA-256 `1e5bcb8f3c38dc062605311d54e692e7ee6cbc8ed732cccb000438d5977933b0`.
- The cumulative DeepSeek estimate is USD `0.197858`; USD `0.802142` remains under the user's USD `1` research limit. Gate D settled estimated usage across v1 and v2 is USD `0.002013` against its USD `0.12` phase cap.

All model traffic used `https://api.deepseek.com`. DeepSeek Workbench, top-up, payment-setting changes, AWS inference, paid travel services, GPU/cloud training, and persistent cloud resources were not used. Provider transaction-level billing remains unavailable; cost is estimated from token usage.

## Next registered correction

A separate v3 preregistration changes the mutation to a city ID outside the task's static candidate set, requires the initial candidate to pass before mutation, and includes only cases 03 and 04. The task 01 and task 02 exposures remain excluded and will not be repeated.
