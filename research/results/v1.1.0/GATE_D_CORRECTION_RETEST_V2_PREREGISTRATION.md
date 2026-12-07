# Gate D correction retest v2 — reflection on uncalled cases

**Registration date:** 2026-12-07
**Parent dataset:** `reflection-repair-v1`
**Parent batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v1` (`PARTIAL_STOPPED_HARNESS_SERIALIZATION_FAILURE`)
**Correction dataset:** `reflection-repair-correction-v2`
**Correction dataset SHA-256:** `1c179a5a35afc5b62c2dd4fa880c42ef3937615f12ab6e58eda59459ac855c94`
**New batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v2`

## Why this is a separate batch

The parent batch made two settled official DeepSeek API calls for `reflection-excluded-city-01` and then stopped when the progress writer attempted to serialize `Decimal` budget values. The database preserved the settled call ledger and final arm results, but not the initial raw proposal. That case remains partial evidence and will not be repeated or treated as a clean raw-output sample. This correction retest uses only the three cases the parent batch never called: `reflection-required-stop-02`, `reflection-date-order-03`, and `reflection-excluded-city-04`.

## Frozen method

Each included case receives one live initial structured proposal, followed by the existing deterministic registered mutation. No Reflection, One Reflection Round, and Bounded Multiple Reflection Rounds are scored against the same mutated candidate; the first revision is physically called once and shared across the latter two arms. A second revision is allowed only when the first still fails. Feedback contains only failed check names plus the generic registered instruction. The validator and its expected outcomes remain hidden from the model. Calls use the same DeepSeek Flash official API, with retries disabled.

This is a controlled seeded-error repair pilot. Three correction cases are reported separately from the one partially recovered parent case; the two batches are not pooled as four complete raw-output records. No statistical significance or naturalistic first-draft error rate is claimed.

## Budget and stop rules

The parent Gate D cap was USD `0.08`; this new batch cap is USD `0.04`; combined Gate D phase cap remains USD `0.12`. Per-run cap is USD `0.013`, maximum three cases and nine model calls, maximum 900 output tokens, and provider retries are zero. Preflight requires the existing DeepSeek balance to be available through the official read-only API and at least twice this batch cap; no balance amount is saved. Stop the whole correction batch after a provider or harness error, structured-output failure, integrity issue, `ModelBudgetError`, reserved/unknown cost, or budget-cap event. Make no retries and do not call remaining cases after a stop.

All requests, city IDs, route/cost estimates, and evaluation are synthetic/local static data. No travel API, DeepSeek Workbench, top-up, payment-setting change, AWS inference, GPU/cloud training, or persistent cloud resource is authorized or used.
