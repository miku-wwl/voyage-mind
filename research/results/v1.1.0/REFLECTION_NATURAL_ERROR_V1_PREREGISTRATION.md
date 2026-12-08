# Gate D — Natural Validator Error Study v1

**Status:** Registered; no model task calls have been issued.  
**Dataset:** `reflection-natural-error-v1`  
**Dataset path:** `backend/app/evaluation/datasets/reflection-natural-error-v1.json`  
**Dataset SHA-256:** `8d2941ed653436e820be7948e9d162395b3f3b0169e0820efff0a5e049817f86`  
**Batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-natural-v1`  
**Provider/model:** DeepSeek API / `deepseek-flash`  
**Planned sample:** 8 fresh feasible synthetic trip requests  
**Budget:** USD 0.040000 batch cap, USD 0.006000 per run, USD 0.120000 Gate D phase ceiling  

## Question

Among fresh direct itinerary proposals that fail VoyageMind's independent validator, how do one bounded model reflection, deterministic OR-Tools repair, and reflection followed by OR-Tools compare on repair, regression, cost, and preservation of unknown real-world constraints?

## Design

Each task receives exactly one unseeded initial `DirectPlanProposal` from the configured live model. The request and static city-ID catalog are unchanged by the runner. The independent evaluator scores the proposal before any repair. A task is a *natural validator error* only when this initial output has a hard-check failure or fails the registered feasible-task outcome. A safe `INSUFFICIENT_DATA` refusal is recorded separately from a constraint violation and remains a task failure for the registered feasible-task completion metric.

For each natural validator error, the runner evaluates four arms:

1. **NO_REFLECTION:** retain and score the initial proposal.
2. **MODEL_REFLECTION:** one model revision receives the original request, initial proposal, and independent validator findings, then is rescored by the same evaluator.
3. **DETERMINISTIC_REPAIR_SOLVER:** run the existing OR-Tools optimizer over the registered static catalog with the original request and independently score its itinerary.
4. **MODEL_REFLECTION_PLUS_SOLVER:** run the same model reflection as arm 2, pass its selected catalog cities into OR-Tools, and independently score the solver result. The reflection call is shared with arm 2 and is counted once.

If an initial proposal passes, no reflection call is made and the reflection arms are marked `SKIPPED_NO_NATURAL_ERROR`; the initial task remains in the natural-error-rate denominator. A solver result for those tasks is not used to claim repair. No output is deliberately weakened or mutated. Each live call has zero retries; the runner refuses replay of the registered output or batch.

## Outcomes

Primary: initial natural validator-error rate and repair success among naturally failing tasks. Secondary: regression rate, each validator check fixed or introduced, safe-refusal count, model calls, tokens, estimated provider-price cost, cost per repaired task, solver status, and unknown real-world constraint preservation. Report task-level denominators and do not infer population rates from this small project-authored sample.

The evaluator is VoyageMind's existing independent direct-proposal and solver evaluator plus a candidate-catalog scope check. Before registration, each task's FEASIBLE witness is checked with the independent deterministic solver. It does not reveal the solver witness or expected outcome to the live model. Current roads, prices, schedules, weather, availability, and bookings are not queried; all route and cost evidence is static or simulated.

## Stop and accounting rules

- The batch can issue at most 16 model calls: 8 initial proposals and at most 8 reflection calls.
- The batch cap is USD 0.040000; each trip run cap is USD 0.006000; output limit is 600 tokens per request.
- Gate D's cumulative phase ceiling remains USD 0.120000; the preflight must include all prior Gate D v1–v3 and this entire new batch cap.
- The existing cumulative DeepSeek ceiling remains USD 1.000000. The runner also requires a valid current PostgreSQL usage hash chain, reconciled cumulative JSON, zero pre-existing reserved/unknown usage, an official read-only catalog and balance preflight, and an isolated local research database.
- The committed runner has separate `--prepare` and `--execute` modes. Preparation issues only official read-only catalog/balance requests and validates the isolated database and every registered cap. Execution repeats those checks immediately before the first model request.
- Any provider/harness failure, unknown/reserved usage, identifier-integrity failure, cap breach, or accounting-chain failure stops the batch and preserves the partial result. No retries, Workbench, top-up, account-setting changes, AWS calls, paid travel service, or new persistent infrastructure are allowed.
- Provider token prices produce an estimate, not a transaction-level billing statement.

## Scope

This is a low-N live-model experiment with synthetic requests, static catalog facts, simulated route/cost evaluation, and project-authored tasks. It is not a human-blind or confirmatory study, and it does not establish real-world itinerary feasibility or general natural-error prevalence.
