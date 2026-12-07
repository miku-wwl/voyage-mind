# VoyageMind v1.1–v2.0 Authorized Model Budget

**Status:** The user authorized up to USD 5.00 in incremental AWS charges on 2026-12-07, with a USD 4.00 operational cap and USD 1.00 safety reserve. DeepSeek's two Gate A runs both returned `NO_GO`; the first AWS attempt also returned `NO_GO`. No downstream paid phase has started. One bounded AWS compatibility retest is registered after restoring its prior unknown-cost hold into the active PostgreSQL ledger.

## Provider and price card

- Gate A provider: AWS Bedrock Converse, `global.amazon.nova-2-lite-v1:0`, invoked from `ap-southeast-2` through the global cross-region profile.
- The [official Sydney Bedrock Price List](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/ap-southeast-2/index.json) current on 2026-12-07 lists standard global cross-region text rates of USD 0.00032 per 1K input tokens and USD 0.00263 per 1K output tokens. The registered card is USD 0.32 / 2.63 per million tokens. No priority, flex, batch, caching, or reasoning premium is enabled.
- Bedrock native structured outputs are not supported for this model. Candidate proposals use function/tool calling and Pydantic validation; evidence must not call this native constrained output.
- DeepSeek was used only through the configured official API after the user explicitly authorized use of existing balance. The user later prohibited access to the DeepSeek account console; no console was accessed. No top-up, card, subscription, or billing setting was changed. The API balance endpoint showed an available existing CNY balance and returned identical pre/post snapshots after two Gate A batches, but it does not provide a transaction-level billing statement or expose automatic-top-up settings.
- Cost Explorer returned USD 0.00 for Amazon Bedrock on UTC 2026-12-06 both before and after the live attempt. Billing data can lag, so neither query settles the failed call. Each [Cost Explorer API request](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/) costs USD 0.01 and is counted inside the operational cap.

## Actual Gate A usage as of 2026-12-07 local time

- One `Converse` request was attempted for `toolcall-smoke-destination-01` from source commit `ccc06dd260896eb89adf3def52db269e6e975d68`. AWS returned `ValidationException`; no model response or tool execution was observed.
- The original adapter recorded no provider token usage or request ID. The application ledger records one `UNKNOWN` attempt and retains USD `0.005853` as unknown cost. Do not release this reservation based only on the failed request type.
- The post-run Cost Explorer query returned USD `0.00` for Amazon Bedrock during UTC 2026-12-06. This is a delayed billing view, not proof that no charge occurred. Final AWS billing remains `PENDING`.
- Two Cost Explorer requests have now been made (preflight and post-Gate-A). Their rate-card estimate is USD `0.02`; one final reconciliation request remains reserved at USD `0.01`.
- Current conservative AWS incremental estimate: USD `0.025853` (`0.02` Cost Explorer request estimate plus `0.005853` unresolved model-call reservation). Planned inference remaining after the unknown hold and final-query reserve: USD `3.964147`; the USD `1.00` safety reserve is untouched.
- No additional paid model request was made after the failure. Direct-vs-Hybrid and all later paid phases remain unstarted.
- A likely cause is the root `title` included in Pydantic-generated tool schemas. AWS Nova's tool guide limits the top-level schema to `type`, `properties`, and `required` and lists `title` as unsupported. The original `ValidationException` message was not retained, so this remains an inference. The offline adapter has since been changed to remove that metadata; no live retry has validated the correction.

## Cumulative AWS limits

| Allocation | Maximum |
| --- | ---: |
| User-authorized cumulative AWS incremental charges | USD 5.00 |
| Operational cap for all AWS charges | USD 4.00 |
| Safety reserve, unavailable to experiments | USD 1.00 |
| Cost Explorer requests used (preflight and post-Gate-A) | USD 0.02 |
| Final Cost Explorer reconciliation request reserved | USD 0.01 |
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

The application ledger prices provider-reported tokens and is an estimate, not an invoice. Cost Explorer API calls cost USD 0.01 each and must also stay within the USD 4.00 operational cap. The preflight, post-Gate-A, and final reconciliation queries have all been used (USD 0.03 estimated total). If another chargeable AWS query or service becomes necessary, deduct its cost from the remaining model allocation before proceeding. Do not use the USD 1.00 reserve to force experiment completion.

## DeepSeek existing-balance allocation

On 2026-12-07, read-only local discovery found `DEEPSEEK_API_KEY` in the current process and Windows user environments. The official `GET /user/balance` endpoint reported an available nonzero CNY topped-up balance and USD 0; `GET /models` returned `deepseek-flash` and `deepseek-v4-pro`. No inference request was sent during discovery. These endpoint responses do not report automatic top-up status.

The user separately authorized at most USD 1.00 from existing DeepSeek balance. Gate A used a stricter USD 0.25 campaign cap, USD 0.05 per run, and the official peak cache-miss rates of USD 0.30/M input and USD 1.20/M output. The selected model was `deepseek-flash`; retries were disabled. Two five-case runs completed 40 model calls and used USD 0.034627 estimated cost, with zero reserved or unknown amount. The initial run returned `NO_GO` because IDs were not captured; the bounded instrumentation retest passed four cases and failed the infeasible-budget case at the eight-tool-call limit. Both raw results and the cumulative token ledger are preserved. No downstream paid DeepSeek study has started; see the [provider discovery](v1.1.0-deepseek-provider-discovery.md) and [correction addendum](v1.1.0-deepseek-gate-a-correction-addendum.md). This allocation does not consume or offset the AWS budget.

The final AWS Cost Explorer query returned USD 0.00 for Amazon Bedrock on UTC 2026-12-06 and 2026-12-07. The AWS `ValidationException` attempt still has unknown usage and its USD 0.005853 reservation remains held; delayed billing means `AWS_FINAL_BILLING = PENDING`. Three Cost Explorer requests have now been made, with a USD 0.03 rate-card estimate. The conservative AWS total estimate is USD 0.035853, and planned AWS model inference remaining under the USD 4.00 operational cap is USD 3.964147.

At close, report provider attempts, input/output tokens, settled estimates, reserved/unknown costs, Cost Explorer results, and newly created AWS resources separately. If billing has not caught up, report `AWS_FINAL_BILLING = PENDING` and retain the local estimate as unconfirmed.
