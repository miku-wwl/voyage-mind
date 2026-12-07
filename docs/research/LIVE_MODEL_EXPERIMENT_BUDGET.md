# VoyageMind v1.1–v2.0 Authorized Model Budget

**Status as of 2026-12-07 close:** The user authorized up to USD 5.00 in incremental AWS charges, with a USD 4.00 operational cap and USD 1.00 safety reserve. AWS Bedrock Gate A and the bounded correction both returned `NO_GO`; no downstream AWS inference ran. DeepSeek's initial/correction Gate A batches returned `NO_GO`, then the separately registered DeepSeek Gate A v2 passed. DeepSeek Gates B–E subsequently ran under the separate existing-balance authorization; Gate E stopped partial after all registered cases had been exposed. Cumulative DeepSeek token-price estimate is USD `0.212263`, with zero reserved or unknown usage; its transaction-level statement is unavailable. DSPy live optimization was not executed. The user explicitly prohibited DeepSeek workbench access; DeepSeek was used only through its configured API.

## Provider and price card

- Gate A provider: AWS Bedrock Converse, `global.amazon.nova-2-lite-v1:0`, invoked from `ap-southeast-2` through the global cross-region profile.
- The [official Sydney Bedrock Price List](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/ap-southeast-2/index.json) current on 2026-12-07 lists standard global cross-region text rates of USD 0.00032 per 1K input tokens and USD 0.00263 per 1K output tokens. The registered card is USD 0.32 / 2.63 per million tokens. No priority, flex, batch, caching, or reasoning premium is enabled.
- Bedrock native structured outputs are not supported for this model. Candidate proposals use function/tool calling and Pydantic validation; evidence must not call this native constrained output.
- DeepSeek was used only through the configured official API after the user explicitly authorized use of existing balance. The user prohibited access to the DeepSeek workbench; no workbench was accessed. No top-up, card, subscription, or billing setting was changed. The API balance endpoint showed an available existing CNY balance and returned identical pre/post snapshots after two Gate A batches, but it does not provide a transaction-level billing statement or expose automatic-top-up settings.
- Cost Explorer returned estimated USD 0.00 for Amazon Bedrock on UTC 2026-12-06 and 2026-12-07 in the final query. Billing data can lag, so these values do not settle either failed call. Each [Cost Explorer API request](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/) costs USD 0.01 and is counted inside the operational cap.

## Actual Gate A usage as of 2026-12-07 local time

- The original `Converse` request for `toolcall-smoke-destination-01` from source commit `ccc06dd260896eb89adf3def52db269e6e975d68` returned `ValidationException`; no model response or tool execution was observed. Its token usage and provider request ID were not recorded, so USD `0.005853` remains `UNKNOWN`.
- One bounded adapter-correction request ran from source commit `7a05e7bab5a29edcfa8749991c7e55ba3f06539a`. It returned another `ValidationException` on the same first registered case; the other four cases were stopped. One provider request ID was captured, but there was no response ID, model response, tool execution, or token usage. USD `0.005730` remains `UNKNOWN`. The exact exception cause is unconfirmed; the schema correction did not establish model compatibility.
- The cumulative AWS batch `voyagemind-v2.0-aws-cumulative` now has two `UNKNOWN` attempts totaling USD `0.011583`; no reported tokens or settled model cost. See `research/results/v1.1.0/AWS_MODEL_USAGE_LEDGER_AFTER_CORRECTION.json`.
- Four Cost Explorer requests have now been made at an estimated USD `0.01` each, total USD `0.04`. The final query showed estimated USD `0.00` for both UTC 2026-12-06 and 2026-12-07. These delayed values do not resolve unknown model usage. Final AWS billing remains `PENDING`.
- Current conservative AWS incremental estimate: USD `0.051583` (`0.04` Cost Explorer request estimate plus `0.011583` unresolved model-call reservations). Headroom under the USD `4.00` operational cap is USD `3.948417`; the USD `1.00` safety reserve is untouched. The shared model-inference batch retains USD `3.958417` under its USD `3.97` cap, but Gate A remains `NO_GO` and this does not authorize additional model calls.
- No further paid AWS model request will run under this Gate A registration. AWS Direct-vs-Hybrid and later AWS model phases remain unstarted because the AWS Gate A prerequisite failed. DeepSeek's separately authorized Gate A v2 passed and enabled its bounded Gates B–E, summarized in the current execution update below.
- The initial failure was attributed as a possible tool-schema issue because the raw service message was not retained. After the adapter removed the identified schema metadata, the retest still failed with `ValidationException`; the root cause remains unconfirmed.

## Cumulative AWS limits

| Allocation | Maximum |
| --- | ---: |
| User-authorized cumulative AWS incremental charges | USD 5.00 |
| Operational cap for all AWS charges | USD 4.00 |
| Safety reserve, unavailable to experiments | USD 1.00 |
| Cost Explorer requests used (four queries) | USD 0.04 |
| Final Cost Explorer reconciliation request reserved | USD 0.00 |
| Shared model-inference campaign cap | USD 3.97 |

All model phases use the same PostgreSQL `ModelBudgetBatch` ID, `voyagemind-v2.0-aws-cumulative`, with a USD 3.97 ceiling. A new process or phase does not reset that ledger. Each model call requires a conservative reservation, uses a maximum of 1,200 output tokens, and has no automatic provider retries. Missing usage stays reserved as unknown and stops later paid calls.

## Ordered phase ceilings

These are maxima within the shared USD 3.97 inference cap, not separate authorizations. Unused phase budget stays available only to later phases after the preceding gate and ledger review.

| Order | Research phase | Maximum model spend |
| --- | --- | ---: |
| 1 | Gate A live tool calling | USD 0.50 |
| 2 | Direct LLM vs Hybrid | USD 1.00 |
| 3 | ReAct vs Plan-and-Execute | USD 1.00 |
| 4 | Reflection | USD 0.50 |
| 5 | Memory and Multi-Agent | USD 0.60 |
| 6 | DSPy prompt optimization | USD 0.37 |
| 7 | Agent Lightning and CPU policy learning | USD 0.00 AWS model spend |

The sum of phase ceilings is USD 3.97. Agent Lightning CPU experiments may use already collected eligible trajectories; no GPU, cloud training, paid travel service, or persistent cloud resource is authorized. Stop a phase if its remaining budget cannot fund a valid paired experiment and its evaluation set.

## Gate A runtime and data scope

The versioned Gate A v2 dataset keeps the five original tasks and their request payloads unchanged: destination lookup, multi-tool planning, observation recovery, untrusted tool content, and infeasible budget. The runner verifies both the new protocol hash and the preserved v1 task hash before execution.

Runtime limits are USD 0.20 per run, USD 0.50 for Gate A, 1,200 output tokens, 12 graph steps, 8 tool calls, and a 60-second timeout. All tool data are simulated or project-authored reference data; this phase does not call travel services, book, pay, or change external accounts. The global profile can process a request in any supported AWS global region, so only synthetic project-authored requests are sent.

Gate A requires recorded model usage and request IDs, validated registered tool execution, observations followed by a later model action, Pydantic-validated structured candidate output, deterministic independent itinerary validation, observed failure recovery, untrusted-content handling, and a correctly reported infeasible request. A failed or incomplete case remains visible and blocks downstream paid phases.

## Reconciliation limits

The application ledger prices provider-reported tokens and is an estimate, not an invoice. Cost Explorer API calls cost USD 0.01 each and must also stay within the USD 4.00 operational cap. All four queries have been used (USD 0.04 estimated total); the final query reported USD 0.00 for each of UTC 2026-12-06 and 2026-12-07 with delayed estimates. The two model attempts remain `UNKNOWN`. Do not use the USD 1.00 reserve to force experiment completion.

## DeepSeek existing-balance allocation

On 2026-12-07, read-only local discovery found `DEEPSEEK_API_KEY` in the current process and Windows user environments. The official `GET /user/balance` endpoint reported an available nonzero CNY topped-up balance and USD 0; `GET /models` returned `deepseek-flash` and `deepseek-v4-pro`. No inference request was sent during discovery. These endpoint responses do not report automatic top-up status.

The user separately authorized at most USD 1.00 from existing DeepSeek balance. Gate A used a stricter USD 0.25 campaign cap, USD 0.05 per run, and the official peak cache-miss rates of USD 0.30/M input and USD 1.20/M output. The selected model was `deepseek-flash`; retries were disabled. The initial and bounded instrumentation runs completed 40 calls and used USD 0.034627 estimated cost; the initial run returned `NO_GO` because IDs were not captured, and the correction passed four cases but failed the infeasible-budget case at the eight-tool-call limit. A separately versioned Gate A v2 then completed 20 calls for USD `0.016758` and passed all five registered checks. Both prior failures remain preserved. This allocation does not consume or offset the AWS budget. See the [provider discovery](v1.1.0-deepseek-provider-discovery.md) and [correction addendum](v1.1.0-deepseek-gate-a-correction-addendum.md).

The final AWS Cost Explorer query returned estimated USD 0.00 for Amazon Bedrock on UTC 2026-12-06 and 2026-12-07. Two AWS `ValidationException` attempts retain USD `0.011583` combined as unknown usage; delayed billing means `AWS_FINAL_BILLING = PENDING`. Four Cost Explorer requests have been made, with a USD `0.04` rate-card estimate. The conservative AWS total estimate is USD `0.051583`; operational-cap headroom is USD `3.948417`, and the shared model batch has USD `3.958417` of accounting capacity, with no further inference allowed by the failed Gate A.

At close, report provider attempts, input/output tokens, settled estimates, reserved/unknown costs, Cost Explorer results, and newly created AWS resources separately. If billing has not caught up, report `AWS_FINAL_BILLING = PENDING` and retain the local estimate as unconfirmed.

## DeepSeek downstream execution update

After the separate Gate A v2 pass, the following already-authorized DeepSeek API phases ran in order. All prices are peak cache-miss token-price estimates, not provider invoices. No DeepSeek workbench was accessed, no balance amount or credential was saved, and no new top-up was made.

| Phase | Calls | Estimated usage | Disposition |
| --- | ---: | ---: | --- |
| Gate A, all three batches | 60 | USD `0.051385` | v2 passed all five checks; earlier failures retained |
| Gate B, Direct vs Hybrid | 64 | USD `0.067920` | 24 final arms, 20 passed and 4 failed; synthetic six-task pilot |
| Gate C, ReAct vs Plan-and-Execute | 60 | USD `0.076540` | Original protocol deviation and controlled correction preserved; correction completed 12 arms with 6/6 success for each strategy |
| Gate D, Reflection | 7 | USD `0.004719` | Two seeded repair cases completed in V3; earlier harness and correction failures preserved |
| Gate E, Memory and Multi-Agent | 27 | USD `0.011699` | Partial; schema and supervisor failures, no retries, all registered cases exposed |
| **Cumulative through Gate E** | **218** | **USD `0.212263`** | Reserved USD `0.000000`; unknown USD `0.000000` |

Gate E's unused USD `0.108301` allocation was not spent or reassigned. USD `0.787737` remains under the separate USD `1.00` DeepSeek existing-balance estimate limit. Gate F DSPy stayed preparation-only: its existing runner is constrained to a dedicated key and official OpenAI endpoint/model, and the ordered Gate E stage did not reach a complete acceptance state. No DeepSeek DSPy provider adaptation or model request was attempted. Agent Lightning remained CPU-only/offline; no AGL model training or weight update ran. The full gate evidence and zero-call DSPy record are linked from the [Research Index](RESEARCH_INDEX.md).
