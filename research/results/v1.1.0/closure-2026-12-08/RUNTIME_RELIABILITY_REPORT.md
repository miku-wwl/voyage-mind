# Runtime reliability report — 2026-12-08

## Changes

The live model path now reserves against project, run, and batch caps before invocation. It records one operation key per logical request, blocks automatic replays of a previously persisted operation, retains unresolved provider cost as `UNKNOWN`, stores sanitized response evidence with a canonical SHA-256 digest, and reconciles ledger counters at transaction commit. The project campaign is row-locked while reserving or settling to serialize concurrent use against its cap.

## Acceptance evidence

- Dedicated PostgreSQL migration and historical usage import reached head `20261207_0006`; import was idempotent.
- Backend regression: `216 passed` against the dedicated closure database.
- Ruff: passed for `app`, `tests`, and `scripts`.
- Mypy: passed for 52 application source files.
- Browser/API E2E: passed using fixture model and simulated travel data. Trip creation, revision, completed run, and infeasible request persisted after API restart.
- No live provider call occurred in the closure; live failure modes were covered with mocked provider responses and PostgreSQL concurrency tests.

## Limits

This validates the code path locally, not multi-host production behavior, provider-specific billing reconciliation, or recovery from a database failover. The production database was not migrated. Project budget counters do not convert token-price estimates into transaction-level invoices. Unknown AWS usage remains unresolved until final billing data arrives.
