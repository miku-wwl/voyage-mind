# Gate D correction retest v3 — guaranteed seeded error, uncalled cases only

**Registration date:** 2026-12-07
**Parent batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v2` (`PARTIAL_STOPPED_INTEGRITY_SEEDED_ERROR_NOT_DETECTED`)
**Dataset:** `reflection-repair-correction-v3`
**Dataset SHA-256:** `17e2f219c83820e19691ff7a099b9191c8a3a6843b5704ba06d90f4f8e1b3234`
**New batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v3`

## Prior exposure and design correction

Gate D v1 exposed `reflection-excluded-city-01` and stopped on a runner serialization error. Gate D correction v2 exposed `reflection-required-stop-02` and stopped after one initial call: the registered replacement city was already present in the model's day-2 candidate, so the mutation changed nothing and the independent validator correctly found no failure. Neither case will be repeated.

V3 uses only previously uncalled cases `reflection-date-order-03` and `reflection-excluded-city-04`. Each run must first produce an initial candidate that passes the independent validator. If the base candidate fails, the batch stops before any reflection call and that case is not counted as a seeded repair trial. For a valid base candidate, the registered deterministic mutation replaces day 1 with `voyagemind-seed-unlisted-city-v3`, an ID that is absent from that case's registered static candidate set. This creates a guaranteed candidate-scope validator failure rather than relying on the model's chosen day-2 city. Validator feedback still contains only failed check names and the generic repair instruction.

No Reflection, One Reflection Round, and Bounded Multiple Reflection Rounds share the same mutated candidate and first revision. A second revision is allowed only if round 1 still fails. There are no provider retries; any provider, structured-output, harness, integrity, budget, reserved-cost, or unknown-cost issue stops the batch immediately.

## Budget and boundary

The total Gate D phase remains capped at USD `0.12`. Settled Gate D v1 and v2 spend totals USD `0.002013`; v3 is capped at USD `0.04`, with USD `0.013` per run, two tasks, at most six model calls, and at most 900 output tokens. The remaining DeepSeek authorization is checked from the cumulative ledger before execution, and preflight requires the existing balance to be available through the official read-only API at twice this batch cap. No balance amount is persisted.

The requests and evaluator use synthetic/local static data only. No travel API, DeepSeek Workbench, top-up, payment-setting change, AWS inference, GPU/cloud training, or persistent cloud resource is used.
