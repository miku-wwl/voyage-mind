# Gate B Adapter Correction Amendment

Date: 2026-12-07 UTC

## Preserved initial execution

The immutable `planning-strategy-pilot-v1` dataset remains SHA-256 `7fdad80490c3063e9665f76c30b62a756aa5e4ce242f416c37807bfd3dbc8833`. Its first live execution is retained in `PLANNING_STRATEGY_PILOT_DEEPSEEK_V1.json` and `.csv`; it is not overwritten or relabeled as a completed comparison.

The first deterministic arm passed. The first `LLM_DIRECT` request returned a provider response with known usage and both provider identifiers, but the structured-output adapter had `parsed = None`. The runner then stopped the batch under its no-retry rule. The prior adapter did not save the visible output or parsing exception detail. The exact cause cannot be recovered from the stored evidence and remains unknown.

## Correction

The direct strategy now requests JSON mode rather than function-call structured output. The prompt includes the registered JSON Schema, the word “JSON,” and an explicit output shape; the response is independently parsed and validated by `DirectPlanProposal`. A settled response that fails parsing carries sanitized visible output, token counts, provider identifiers, and an error class into the run record. Hidden reasoning blocks and provider response headers are removed before output evidence is persisted.

This adapter change follows the official [DeepSeek JSON Output documentation](https://api-docs.deepseek.com/guides/json_mode/), which specifies `response_format: {"type":"json_object"}`, JSON instructions and an example in the prompt, and a reasonable output limit. JSON mode guarantees JSON-form output only; it does not replace VoyageMind's schema and hard-constraint validation.

## Retest boundary

- Execution label: `CORRECTION_RETEST`.
- Prompt version: `voyagemind-gate-b-planning-strategies-json-v2`.
- The same six synthetic/static tasks, four arms, model name, and independent evaluator are retained.
- The initial result is linked by its file path and SHA-256 in the retest artifact.
- The existing batch ID and USD `0.25` cap are reused, so the USD `0.001116` initial estimate consumes part of that cap.
- Per-run cap remains USD `0.03`; output limit remains 600 tokens; tool-loop limit remains three steps and four calls; provider retries remain zero.
- Stop on provider failure, unknown or pending usage, evaluation failure, or a cap boundary. No automatic retry.
- A fresh read-only official API balance preflight must pass before the first retest call; a second read-only balance check follows execution.
- No DeepSeek Workbench, payment, top-up, travel-provider API, booking, or persistent cloud service is used.

This is a corrective continuation of the same pilot, not an independent replication or a statistical comparison. The original partial result remains part of the evidence set.
