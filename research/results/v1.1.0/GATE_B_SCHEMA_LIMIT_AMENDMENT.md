# Gate B Schema Limit Amendment

Date: 2026-12-07 UTC

## Preserved JSON-mode execution

The JSON Output correction run is preserved in `PLANNING_STRATEGY_PILOT_DEEPSEEK_V2.json` (SHA-256 `32032b90d94e5612a95470aa6f125e4df2a5dca239b2d4d9fc9a455e470b46a0`) and `.csv` (SHA-256 `91b4c4d046073a3946665bd2c8cdb2f2084b2e852453c62576f44107ba012cf4`). From source `f4daca51b7861c55d83b8fbc44634d9146c8848e`, it completed 15 of 24 arms: 14 task passes and one parser failure, with nine later arms blocked. All 21 completed model calls have request and response IDs. Usage was 60,799 input tokens, 5,452 output tokens, and USD `0.024793` estimated cost; reserved and unknown cost are zero.

The failed response's visible JSON was preserved after hidden-reasoning sanitization. Offline inspection found a 543-character user-facing summary against the adapter's 500-character schema maximum. The complete response was 903 characters. Applying the otherwise unchanged proposal and independent evaluator to the unmodified output under a 1,200-character limit succeeds with zero hard-constraint violations and all three registered unknown constraints preserved. This diagnostic is not used to relabel the V2 run: its registered result remains `FAILED` and its remaining arms remain `BLOCKED`.

## Prospective correction

The structured proposal summary maximum is raised to 1,200 characters and the prompt requests a concise summary within that bound. The model output limit remains 600 tokens. The same dataset, model, tool boundary, and independent evaluator remain fixed. A new run uses prompt version `voyagemind-gate-b-planning-strategies-json-schema-v3`, execution label `SCHEMA_LIMIT_RETEST`, and a fresh result path linked to the V2 result hash above.

The initial V1 and JSON-mode V2 costs share batch `voyagemind-v2.0-deepseek-gate-b`: database total USD `0.025909` estimated, USD `0` reserved, USD `0` unknown, with USD `0.224091` remaining under its USD `0.25` cap. The authorized cumulative DeepSeek research estimate is USD `0.077294` including Gate A. The correction runner enforces the same per-run and batch caps and stops on any provider error, validation failure, pending/unknown usage, or budget exhaustion. It makes no automatic retries.

An additional read-only official API balance preflight must pass before this retest. The prior V2 postflight remained above the two-times-batch-cap threshold; balance amounts are not persisted. No Workbench access, top-up, travel-provider call, booking, or persistent cloud resource is permitted.
