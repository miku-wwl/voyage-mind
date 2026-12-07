# Gate C — ReAct vs Plan-and-Execute preregistration

**Status:** `REGISTERED_NOT_EXECUTED` until the live runner begins
**Dataset:** `react-vs-plan-execute-v1`
**Dataset SHA-256:** `6b4f5253e5c135ca0578972f9e7ea949c50f56e4b1c81b8aa9906e43b1cb658e`
**Prompt version:** `voyagemind-gate-c-react-plan-execute-json-v1`
**Batch:** `voyagemind-v2.0-deepseek-gate-c`

The preregistration is supplemented by `GATE_C_LEDGER_RECONCILIATION_AMENDMENT.md`, which freezes the exact historical-artifact reconciliation required by the current PostgreSQL snapshot.

## Question and design

This six-task paired pilot compares two live DeepSeek strategies: a ReAct loop that chooses each next tool after reading the prior observation, and an independent Plan-and-Execute runtime that first returns a structured executable plan, then runs dependency-ready steps, records completion status, and may revise remaining work once after an actual failure. Both arms produce an un-repaired structured itinerary and use the same independent validator. Neither arm invokes OR-Tools. The first arm order alternates across tasks.

The six synthetic tasks are reused from Gate B to hold requests and information boundaries constant. They have prior study exposure and are not held out, blind, or independent challenge cases. Three use closed-world facts and three use open-world local catalog discovery.

One open-world case registers a single transient failure for the local `search_destinations` fixture. The failure is injected on the first matching call and subsequent calls use the unchanged local fixture. This measures recovery from a synthetic tool disturbance only; no external service or persistent data changes.

## Frozen limits

- Provider/model: official DeepSeek API, `deepseek-flash`; no Workbench access.
- Price card: USD 0.30 / million input tokens and USD 1.20 / million output tokens, peak-price conservative estimate.
- Provider retries: zero. Hidden reasoning is neither requested nor persisted.
- Per run: USD 0.015 conservative reservation cap; 500 output tokens; maximum four tool calls.
- ReAct: at most three action-observation turns.
- Plan-and-Execute: at most four pending plan steps and one observation-driven plan revision.
- Batch/phase cap: USD 0.180 inclusive of settled, reserved, and unknown cost; this cap is inside the cumulative USD 1 existing DeepSeek balance limit.
- The preflight must find no prior reserved/unknown usage, reconcile the prior database total with the committed ledger, verify the official read-only balance endpoint, and fit Gate C's full cap under the cumulative authorization. Balance amounts are not written to artifacts.
- Stop the paid batch on provider failure with unknown usage, any reserved/unknown cost, a budget reservation failure, or runner integrity failure. Do not retry. A settled semantic/schema failure is recorded as a failed arm and is not repaired by a second call.

## Outcomes and metrics

Primary outcome: task success under the independent constraint validator. Secondary measures: hard-constraint violations, preservation of unknown real-world constraints, information discovery, model/tool calls, repeated tool calls, plan-step completion/failure/block/supersession, plan revision count, synthetic fault recovery, token usage, latency, and estimated cost. Report paired outcomes descriptively only; six pairs do not support a significance or generalization claim.

All route, stay, and price evidence remains synthetic or static. This pilot does not establish real-world travel feasibility, provider-service reliability, or held-out performance.

## Reproduction

From `backend/`, run:

```powershell
$env:PYTHONPATH = "."
python scripts/run_gate_c_planning_comparison.py --mode live
```

The runner refuses a dirty worktree, a changed dataset, an existing output path, a mismatched model/price card, unreconciled prior ledger totals, or a budget/balance preflight failure. It writes the raw sanitized JSON and paired CSV under `research/results/v1.1.0/` and records provider-issued request/response identifiers and token usage without credentials or hidden reasoning.
