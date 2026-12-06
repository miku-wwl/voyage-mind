# VoyageMind v1.1–v2.0 Authorized Model Budget

**Status:** The user authorized up to USD 5.00 in incremental AWS charges on 2026-12-07, with a USD 4.00 operational cap and USD 1.00 safety reserve. This file records the bounded plan; it is not evidence that any model call succeeded.

## Provider and price card

- Gate A provider: AWS Bedrock Converse, `global.amazon.nova-2-lite-v1:0`, invoked from `ap-southeast-2` through the global cross-region profile.
- The [official Sydney Bedrock Price List](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/ap-southeast-2/index.json) current on 2026-12-07 lists standard global cross-region text rates of USD 0.00032 per 1K input tokens and USD 0.00263 per 1K output tokens. The registered card is USD 0.32 / 2.63 per million tokens. No priority, flex, batch, caching, or reasoning premium is enabled.
- Bedrock native structured outputs are not supported for this model. Candidate proposals use function/tool calling and Pydantic validation; evidence must not call this native constrained output.
- DeepSeek's existing official API balance was inspected without a model request. Auto-recharge status could not be verified, so no DeepSeek inference will be charged. No top-up, card, or subscription was added.
- Cost Explorer returned USD 0.00 for Amazon Bedrock on 2026-12-06. Billing data can lag, so this is only a preflight baseline. Each [Cost Explorer API request](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/) costs USD 0.01 and is counted inside the operational cap.

## Cumulative AWS limits

| Allocation | Maximum |
| --- | ---: |
| User-authorized cumulative AWS incremental charges | USD 5.00 |
| Operational cap for all AWS charges | USD 4.00 |
| Safety reserve, unavailable to experiments | USD 1.00 |
| Cost Explorer preflight request already used | USD 0.01 |
| Cost Explorer post-Gate-A and final reconciliation reserve | USD 0.02 |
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

The application ledger prices provider-reported tokens and is an estimate, not an invoice. Cost Explorer API calls cost USD 0.01 each and must also stay within the USD 4.00 operational cap. The preflight query and two reserved reconciliation queries are included above. If another chargeable AWS query or service becomes necessary, deduct its cost from the remaining model allocation before proceeding. Do not use the USD 1.00 reserve to force experiment completion.

At close, report provider attempts, input/output tokens, settled estimates, reserved/unknown costs, Cost Explorer results, and newly created AWS resources separately. If billing has not caught up, report `AWS_FINAL_BILLING = PENDING` and retain the local estimate as unconfirmed.
