# Gate E V4 Post-Run Audit

**Disposition:** `PARTIAL_STOPPED_MULTIAGENT_OUTPUT_SCHEMA`  
**Protocol:** `voyagemind-v2.0-memory-multiagent-live-v4-concise-summary`  
**Source commit:** `e4157ac8ab6f21fc4b06d559ec2bf3629bad9a91`  
**Dataset/protocol SHA-256:** `db9489346cab14ad010a57983c516af13411f5eb6708953e838102341ff60ba4`

## Outcome

V4 completed all eight memory/context arms for `confirmed-transport-conflict-03`. Each decision passed the registered task-success and hard-constraint checks and correctly requested clarification on the conflict. However, the new 300-character prompt instruction was not consistently followed: seven of eight summaries were 305–353 characters, though all remained within the unchanged 500-character JSON schema. This is prompt-adherence evidence, not a schema failure.

The direct baseline and sequential-specialist arms also completed successfully for `multiagent-auckland-rotorua-01`. The first live supervisor planner call stopped with `OutputParserException`: the model returned `selected_roles` instead of the required `worker_roles` property. No retry was made. The remaining five arms were blocked, including all patterns for `multiagent-queenstown-te-anau-02`. Because the first multi-agent case has prior model exposure, a later registration may use only the second, still-unexposed multi-agent case.

## Reconciliation

| Evidence | Result |
| --- | ---: |
| Completed / failed / blocked arms | 10 / 1 / 5 |
| Provider calls | 13 |
| Provider request IDs / response IDs | 13 / 13 |
| Input / output tokens | 15,195 / 1,441 |
| PostgreSQL attempts / pending / unknown | 13 / 0 / 0 |
| PostgreSQL batch estimated / reserved / unknown cost | USD `0.006294` / `0.000000` / `0.000000` |
| V4 cap / remaining after run | USD `0.116203` / `0.109909` |
| Read-only API balance postflight | Available; amount not persisted |

V2, V3, and V4 together used USD `0.010091` of the original Gate E phase cap USD `0.120000`; USD `0.109909` remains. Cumulative DeepSeek token-price estimate is USD `0.210655`; the full remaining phase allocation would bring it to USD `0.320564`, below the user's USD `1` ceiling. Reserved and unknown usage are zero. The estimate is reconciled to PostgreSQL token usage, not a transaction-level provider statement.

## Preserved files

- `MEMORY_MULTIAGENT_DEEPSEEK_V4_CONCISE_SUMMARY.json`: immutable V4 result; SHA-256 `1c6a21f1e6525da72959d0b1fd22882df91d3faa07e9b66eb5b468bbd5b1c1f8`.
- `MEMORY_MULTIAGENT_DEEPSEEK_V4_CONCISE_SUMMARY.csv`: row-level export; SHA-256 `3646d6b39d68647529a9a4f06b52e0b573fa7afdd3cd42f4236bec01747eeecd`.
- `DEEPSEEK_MODEL_USAGE_LEDGER.json`: records all 13 identified calls, settled usage, and zero reserved/unknown cost.

No V2/V3 memory case or V4-exposed multi-agent case is eligible for another call. No DeepSeek Workbench, account console, top-up, payment-setting change, paid travel API, cloud resource, or GPU run occurred.
