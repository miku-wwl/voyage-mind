# Runtime reliability report — 2026-12-08

## Changes

The live model path now reserves against project, run, and batch caps before invocation. It records one operation key per logical request, blocks automatic replays of a previously persisted operation, retains unresolved provider cost as `UNKNOWN`, stores sanitized response evidence with a canonical SHA-256 digest, and reconciles ledger counters at transaction commit. The project campaign is row-locked while reserving or settling to serialize concurrent use against its cap.

## Acceptance evidence

- Dedicated PostgreSQL migration and historical usage import reached head `20261207_0006`; import was idempotent.
- Backend regression on the current research branch: `236 passed` at source `e68633c046f8c762b342bd499801f18eff101ea1` against isolated `voyagemind_closure_test_20261208d`; Ruff, mypy and Alembic check passed. GitHub CI for this newer branch is pending.
- Ruff: passed for `app`, `tests`, and `scripts`.
- Mypy: passed for 54 source files.
- Browser/API E2E: passed using fixture model and simulated travel data. Trip creation, revision, completed run, and infeasible request persisted after API restart.
- The backend regression suite used fixture/simulated mode and made no live provider calls. Separately, the bounded DSPy research runs issued 122 DeepSeek API requests under their registered run/batch caps; those costs and response evidence are reported in `DSPY_OPTIMIZATION_RESULTS.json` and `COST_RECONCILIATION.json`.
- PR #10 head `6cc77496e728b0b5ef071fef149226c5a25acfa2` was merged after CI passed migrations, PostgreSQL integration, browser restart persistence, and container runtime health. This does not constitute CI for the current research branch.

## Limits

This validates the code path locally, not multi-host production behavior, provider-specific billing reconciliation, or recovery from a database failover. The production database was not migrated. Project budget counters do not convert token-price estimates into transaction-level invoices. Unknown AWS usage remains unresolved until final billing data arrives.
