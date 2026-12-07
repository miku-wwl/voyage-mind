# VoyageMind architecture review — 2026-12-08

## Scope reviewed

Review baseline was current `main` at `165178fefa16e2f748926755ae39dc338dc28f6a`. The closure branch adds project-wide provider budget accounting, immutable usage evidence, safer response handling, reproducibility tooling, and container-context exclusions. It does not migrate a production database or change the deployed product runtime.

## Main flow

The React frontend calls the FastAPI backend. The backend stores trips, revisions, agent runs, events, and model attempts in PostgreSQL. LangGraph orchestrates the fixture or live model workflow; read-only tools provide observations; the deterministic OR-Tools planner and independent validators check the candidate itinerary. Research evaluation records are distinct from ordinary product runs.

## Changes reviewed

- A provider-scoped, immutable project campaign gates reservations in addition to the existing run and batch limits. Historical estimates are imported from a hash-pinned manifest.
- A hash-chained append-only ledger reconciles reserved, estimated, unknown, and token totals with campaign counters. Database triggers reject ledger mutation, campaign deletion/truncation, and unauthorized cap/identity changes.
- Duplicate operation keys are rejected before another provider request. A request outcome that cannot be established remains `UNKNOWN` and reserved against the cap.
- Provider responses are sanitized before entering graph state/checkpoints; a bounded response-evidence payload is separately hashed and linked to settlement.
- Docker build contexts now exclude nested env files and secret directories.
- CI action references were moved to pinned official action commits and updated action major releases.

## Risks and remaining work

- The migration and historical import were exercised only against the dedicated closure PostgreSQL database. They must be applied through the normal reviewed release migration path before any production model call; no user/product database was changed.
- The ledger hash chain is tamper-evident within the database, not externally signed or immutable against a privileged database owner who can disable triggers and rewrite history.
- Response sanitization is defense in depth. Provider SDKs, exception text, and future schema fields still require review; raw provider responses must not be logged or persisted outside the bounded sanitized evidence path.
- Only DeepSeek and AWS historical campaigns were seeded. Any other live provider is rejected until its cumulative authorization and opening balance are explicitly reconciled.
- Both current CI images passed the configured Trivy `HIGH,CRITICAL` gates and runtime health checks. Docker Hub rights remain unverified, so no image was published.
- A blind independent evaluation, complete Gate E multi-agent result, DSPy optimization, live-agent generalization, and actual model-weight training remain absent.

## Decision

The architecture is stronger for budget enforcement and evidence integrity in local acceptance, but the evidence does not support a production release or v2.0.0 completion claim. Overall disposition remains `PARTIAL_GO`.

## Current-branch supplemental review

The implementation checkpoint `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139` contains the bounded product Reflection node and multi-agent supervisor/worker control flow, public route/weather observations that remain advisory-only, and the DSPy GEPA runner. The backend suite passed 237 tests on isolated PostgreSQL database `voyagemind_closure_test_20261208e`; Ruff, mypy and Alembic schema checks passed. Chromium product E2E was performed separately on source `171208bb70b0943ab5b25ad2304579e013cfb6c9` in an isolated database. It has not yet passed exact-SHA GitHub CI and is not deployed to `main`.

The b2 DSPy pilot is a completed live API prompt-search pilot with no measured score change; it does not change the application runtime's default Fixture behavior. The public 24-case held-out split was processed by current-branch E2E after that pilot was frozen; it is product regression evidence only. No independent human-blind review or LLM weight training was performed.
