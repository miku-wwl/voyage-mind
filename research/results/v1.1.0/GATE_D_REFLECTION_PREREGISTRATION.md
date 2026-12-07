# Gate D — reflection preregistration

**Registration date:** 2026-12-07  
**Dataset:** `reflection-repair-v1` (SHA-256 `d48ccdfb8aa745f7a2e9230e08364c0c8e2b88edaccbbf9311db72065334f728`)  
**Study batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v1`

## Question and design

Does structured validator feedback help the live model repair a travel proposal after a bounded, controlled constraint fault? This four-task synthetic repair pilot measures repair capability under seeded errors. It does not estimate how often an unprompted first draft is wrong.

For each task, DeepSeek first returns one structured candidate. The raw visible proposal is retained. A deterministic mutation registered in the dataset creates the common starting candidate for all conditions:

- **No Reflection:** score the common candidate without a model revision.
- **One Reflection Round:** send the common candidate and generic validator feedback to the model once, then independently revalidate it.
- **Bounded Multiple Reflection Rounds:** share the same first revision and allow one further call only if the first revision still fails validation.

Feedback contains only failed check names and a generic instruction to satisfy the original request. It does not contain an expected itinerary, replacement city, solver output, hidden evaluator label, or chain of thought. The same initial model candidate and seeded mutation are shared across arms. The initial and first-revision calls are physically issued once; reports must not double-count their cost.

## Evaluation and budget

Primary metric: independent validator task success. Secondary metrics: failed checks before and after reflection, repaired checks, newly introduced violations, unknown-constraint preservation, additional calls, tokens, and estimated cost. The independent evaluator applies VoyageMind's request constraints plus a registered static-city-scope check.

Tasks are project-authored. The runtime uses static city identifiers and deterministic simulated route/cost estimates only. Route geometry, current prices, availability, schedules, and bookings remain unverified. Model: DeepSeek Flash through the official API, JSON structured output, thinking disabled, zero retries, maximum 900 output tokens, USD 0.02 per-run cap, USD 0.08 batch cap, USD 0.12 phase cap. Maximum model calls: 12. Gate D starts from cumulative estimated usage USD 0.195845; maximum cumulative estimate at the batch cap is USD 0.275845, within the existing USD 1 limit.

Stop the entire batch after any provider/harness failure, unknown or reserved usage, budget reservation failure, or integrity failure. No retries. Preserve failed and blocked outcomes. The DeepSeek balance check uses its official read-only API endpoint. No Workbench, top-up, payment-setting change, AWS call, paid travel service, or persistent resource is permitted.

## Limitations

Four tasks and one model support a pilot result only. Seeded faults test bounded validator-guided repair, not naturalistic reflection quality or first-draft accuracy. No statistical significance or real-world itinerary feasibility is claimed.