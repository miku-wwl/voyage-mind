# Local runtime validation — 2026-12-08

## Passed

- Backend on the current research branch: `uv run --locked ruff check app scripts tests`, `uv run --locked mypy app scripts/run_dspy_optimization.py`, full `uv run --locked --extra dspy pytest -q` — **236 passed** at source `e68633c046f8c762b342bd499801f18eff101ea1` against isolated database `voyagemind_closure_test_20261208d`. Alembic check reported no new operations.
- Frontend on current research branch: `pnpm lint` passed, `pnpm test` — **76 passed**, and `pnpm build` completed. Build warns that the minified itinerary-map chunk is approximately 1.1 MB; Node also emitted a deprecation warning.
- Browser: current-branch Chromium E2E passed against a fresh isolated `voyagemind_e2e_20261208` database with Fixture/Simulated Data and zero cost caps. The 30-case fixture evaluation and three 72-case research-strategy runs completed, the served API source SHA matched the branch checkpoint, no console errors occurred, and mobile layouts had no horizontal overflow. This run processed the public 24-row `held_out_test` split after the DSPy pilot was frozen; it is product regression evidence, not a blind evaluation. Twenty-two screenshots were created under ignored `work/` and are not committed. API process-restart persistence remains evidenced only by PR #10 CI, not by this current-branch local E2E.
- Containers: `docker compose build backend frontend` completed for both images without starting or replacing services.
- Dependencies: `pip-audit` of the locked Python dependency export and `pnpm audit` against the official npm registry reported no known vulnerabilities.
- Research evidence: the unified manifest covers 127 assets, reports zero missing local Markdown links, verifies 55 recorded source commits, and matches 22 dataset hashes to manifest/source blobs. Two historical checksum mismatches remain explicitly labeled.

## Observed warnings / boundaries

- Frontend production build reports an approximately 1.1 MB minified MapLibre itinerary chunk; build succeeds, but code splitting could improve initial download size.
- Node emitted a deprecation warning during the build; it did not fail compilation.
- Docker builds produced local images only. Local Gitleaks and image vulnerability scanners were unavailable; the exact PR head later passed GitHub's full-history secret scan and both configured Trivy image gates.
- All PostgreSQL integration used a dedicated closure database. Existing project databases and containers were not migrated, stopped, or removed.
- GitHub PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10), head `6cc77496e728b0b5ef071fef149226c5a25acfa2`, was merged to main after passing CI run [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539), including PostgreSQL integration, Chromium product journey, API restart persistence, both container runtime health checks, and high/critical Trivy gates. The current implementation checkpoint `e68633c046f8c762b342bd499801f18eff101ea1` still needs a new PR and exact-SHA CI.
