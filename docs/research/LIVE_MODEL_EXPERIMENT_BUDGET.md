# VoyageMind live model experiment budget

**Status:** proposal only — no VoyageMind live-model call has been authorized or executed.
**Pricing checked:** 2026-12-06 (UTC date of the source check; recheck immediately before any run).

## Candidate provider and model

- Provider: OpenAI API, direct official endpoint `https://api.openai.com/v1`.
- Candidate: `gpt-5.4-mini-2026-03-17` through DSPy 3.5.0.
- Standard text rates currently listed by OpenAI: **$0.75 / 1M input tokens**, **$4.50 / 1M output tokens**, and **$0.075 / 1M cached input tokens**. VoyageMind disables DSPy response caching, so cached-input savings are not included. OpenAI lists no free rate tier for this model. See [official pricing](https://developers.openai.com/api/docs/pricing?latest-pricing=standard&latest-pricing-expanded=true&site_locale=en) and [model limits and capabilities](https://developers.openai.com/api/docs/models/compare?model=gpt-5.4-mini).
- The API model page lists a 400K context window and 128K maximum output. DSPy 3.5.0 locally rejects GPT-5 reasoning models configured below a 16K output limit, so the runner **requires an explicit output ceiling of at least 16K**; use 16K for this proposal. This is a local library constraint, not a claim that every answer will use 16K tokens.
- The live runner requires a dedicated authorization flag, dedicated API key, exact official endpoint, explicit model-call and USD caps, explicit prices, and a clean committed source tree. It reads no generic key. The actual runner is still `NOT_EXECUTED`.

## Cost model and limitations

For a deliberately conservative planning example, use 12K input tokens and a 16K output ceiling per model request:

```text
input:   12,000 × $0.75 / 1,000,000 = $0.009
output:  16,000 × $4.50 / 1,000,000 = $0.072
per-request reservation example:                 $0.081
```

The 12K input figure is an estimate, not a hard input-token limit. The implemented guard reserves against UTF-8 prompt bytes plus a 512-token overhead and the configured output ceiling before every provider request. It has independent call and cost ledgers for GEPA and the frozen-candidate validation pass. A run writes a `RUNNING` manifest before its first request and records a redacted failure status if a provider or budget error interrupts it. The guard is a conservative local estimate, not a provider-side billing cap; only the provider invoice can establish confirmed charges. Recheck pricing, model limits, taxes, account tier, and usage controls before any separately authorized run.

## Proposed tiers

These are ceilings for approval discussions, not permission to spend. Each tier reserves 52 calls for baseline and candidate scoring on the 26 scorable validation examples (the remaining eight validation cases are explicitly `NOT_TESTED`). The other calls are the maximum GEPA ledger allowance. GEPA may use fewer requests or stop early.

| Tier | Hard request cap | GEPA request allowance | Frozen validation reserve | Illustrative cap at $0.081/request | Suggested approval ceiling (+50%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Minimal smoke | 80 | 28 | 52 | $6.48 | **$10** |
| Small comparison | 300 | 248 | 52 | $24.30 | **$37** |
| Extended research | 1,000 | 948 | 52 | $81.00 | **$122** |

The request-level illustration assumes all calls reach both the 12K input estimate and 16K output cap. The live guard measures each actual serialized prompt and refuses a request if the local cost reservation or phase call count would exceed its cap. A 50% allowance does not make the estimate a guarantee; oversized prompts or provider-side accounting can differ.

## Workload formulas

Live strategies are not implemented, so a per-strategy dollar result would be fabricated. Use these formulas only after the live adapter and its actual call trace have been validated:

```text
strategy upper estimate = scenarios × trials × requests per scenario × $0.081
multi-agent upper estimate = scenarios × trials × sum(worker, supervisor, and repair requests) × $0.081
repeated-trial estimate = single-trial estimate × trial count
```

For scale only, evaluating all 26 scorable validation cases once costs up to **$2.106 per strategy request** when each case uses one model request; three repeated trials would be up to **$6.318**. Tool-calling, ReAct, reflection, and multi-agent strategies can make several requests per scenario, so substitute measured request counts before approving them. Provider variability, token lengths, and retry behavior must be recorded. This repository's fixture strategies do not incur those API charges.

### DSPy optimization

DSPy uses TRAIN examples to propose prompt changes and DEVELOPMENT to select among them. VALIDATION is opened only after the candidate is frozen, for paired manual-versus-optimized scoring; HELD_OUT_TEST is never loaded by the runner. GEPA metric calls are not equivalent to provider model requests, so the provider-call ledger is authoritative for the local stop. The three tiers above include the 52 validation requests and assign all remaining call capacity to GEPA. The exact spend depends on reflection requests and prompt lengths.

### Memory embeddings

There is no embedding integration or embedding request in VoyageMind v0.6. A candidate for a future authorized study is OpenAI `text-embedding-3-small`, currently listed at **$0.02 / 1M input tokens**; see the [official model pricing](https://developers.openai.com/api/docs/models/text-embedding-3-small). At that rate, 100K tokens for a one-time synthetic corpus would be $0.002 before retries and query embeddings. This estimate excludes storage, database hosting, and any future re-embedding after a model or corpus change. Local lexical memory remains the active zero-API baseline.

### Other tools and services

Paid maps, flights, accommodation, rental cars, web search, GPU training, cloud resources, and booking services remain **$0 authorized**. No vendor tier or quota is assumed. Public read-only geocoding, routing, and weather evidence from v0.5 remains separate from this proposal and is not a paid-model experiment.

## Minimal recommendation

If a later explicit authorization is granted, begin with one small DSPy smoke using the **80-request / $10** ceiling, a dedicated API key and account-level spend alert, the exact committed source SHA, no held-out data, and the existing zero-paid travel-tool policy. First verify current prices and the account's actual quota. Stop before broad agent-strategy trials if the smoke reaches a budget limit or produces no valid frozen candidate. No tier is pre-authorized by this document.
