# VoyageMind v1.1–v2.0 Stage-gated API Budget Proposal

**Status:** Proposal only. The currently authorized paid API budget is USD 0. No VoyageMind live-model call has been made.
**Prepared:** 2026-12-07
**Scope:** Model API usage for the ordered live research stages. This proposal grants no permission by itself.

This document supersedes the earlier DSPy-led budget proposal. Paid research now follows the required order: live tool calling, Direct LLM vs Hybrid, ReAct vs Plan-and-Execute, Reflection, Memory and Multi-Agent, DSPy, then Agent Lightning and learning. A later paid phase remains locked until its prerequisite gate passes.

## Proposed authorization choices

The requested cumulative budget choice is still awaiting the user's response. Selecting USD 0 keeps all model calls disabled. A USD 5 or USD 10 choice would authorize cumulative model API spending up to that total, subject to these stage gates and the per-phase caps below. It does not authorize GPU or cloud training, paid travel-provider calls, cloud resources, or spending above the chosen total.

| Stage | USD 10 proposal | USD 5 proposal |
| --- | ---: | --- |
| v1.1 Live Tool-Calling Smoke (Gate A) | Up to $1 | Up to $1 |
| v1.2 Direct LLM vs Hybrid (Gate B) | Up to $3 | Continue only after Gate A; set a smaller cap from measured smoke costs |
| v1.3 ReAct vs Plan-and-Execute | Up to $3 | Continue only after v1.2; set a smaller cap from measured costs |
| v1.4 Reflection | Up to $2 | Continue only after v1.3; set a smaller cap from measured costs |
| Safety reserve | $1 unallocated | Keep the remaining amount unallocated until the preceding stage is reconciled |
| v1.5 Memory/Multi-Agent, v1.6 DSPy, v2.0 learning/training | $0 included | $0 included |

The USD 5 tier deliberately does not promise completion of every stage. After each gate, use measured request counts and current rates to decide whether the remaining authorized amount supports the next phase. Stop when it does not. Do not consume the reserve to force coverage, and do not begin DSPy or training under this first authorization.

## v1.1 smoke limits

The registered smoke runner enforces an explicit approved-batch flag, a maximum USD 1.00 batch cap, a maximum USD 0.20 per run, and runtime limits of 1,200 output tokens, 12 graph steps, and 8 tool calls. These are local controls for the smoke only. A larger cumulative authorization does not raise these caps. Any later increase requires a versioned protocol and budget revision.

The smoke uses `LIVE_MODEL + SIMULATED_DATA`; its registered tools query synthetic or static project reference data. It does not authorize live routes, accommodation, weather, booking, payment, or other travel-provider calls.

## Recheck before every paid stage

Immediately before a stage, verify the official model ID and capabilities, exact tool/structured-output compatibility, input/output and reasoning-token prices, cached-token rules, context and output limits, rate limits, account quota, and provider-side usage controls. The v1.1 protocol's `gpt-6-luna` is a candidate, not a final selection or price quote. Replace it only through a reviewed protocol update before a run.

Recalculate a conservative per-request reservation from the exact prompt, maximum output, current rate card, retries, and measured prior-stage traces. A local ledger is an application guardrail, not a provider billing hard limit. Configure the provider's own spend/usage limit where available. Reconcile usage from provider responses and statements before allocating the next phase. If usage is missing or uncertain, retain the reservation and stop.

VoyageMind's PostgreSQL ledger must remain authoritative for all paid code paths: Direct LLM, tool calling, ReAct, Plan-and-Execute, Reflection, Multi-Agent, embeddings, DSPy, and any Agent Lightning API usage. Check single-run and shared batch reservations, concurrent calls, retries, resume behavior, timeouts, failed requests, unknown usage, and token accounting. No hidden retries or automatic spend increases are permitted.

## Credentials and zero-cost default

The current configuration is `FIXTURE_MODEL`, without an API key, API base, versioned price card, or nonzero cost caps. Do not place credentials in this document, source control, evidence bundles, or chat. Configure a dedicated provider key through a user-approved local secret mechanism only after budget authorization and account controls are verified. A consumer subscription is not developer API access.

Without a valid provider configuration or authorization, report `LIVE_PROVIDER = BLOCKED` and `LIVE_MODEL_VALIDATION = NOT_TESTED`. Fixture and mock-contract results remain separate from live results. GPU, model-weight training, paid travel APIs, and new cloud resources retain USD 0 authorization and require separate approval.
