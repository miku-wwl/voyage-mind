# Local runtime validation — 2026-12-08

## Passed

- Backend: `uv run --frozen ruff check app tests scripts`, `uv run --frozen mypy app`, and full `uv run --frozen pytest -q` — **217 passed** against the dedicated closure database.
- Frontend: `pnpm lint`, `pnpm test` — **76 passed**, and `pnpm build` completed.
- Browser: Chromium E2E completed against local API + frontend using fixture-model/simulated-data mode; API restart persistence checks passed. Twenty-one screenshots are retained in `browser-evidence/`.
- Containers: `docker compose build backend frontend` completed for both images without starting or replacing services.
- Dependencies: `pip-audit` of the locked Python dependency export and `pnpm audit` against the official npm registry reported no known vulnerabilities.
- Research evidence: the unified manifest covers 123 assets, reports zero missing local Markdown links, verifies all recorded source commits, and matches 21 dataset hashes to manifest/source blobs. Two historical checksum mismatches remain explicitly labeled.

## Observed warnings / boundaries

- Frontend production build reports an approximately 1.1 MB minified MapLibre itinerary chunk; build succeeds, but code splitting could improve initial download size.
- Node emitted a deprecation warning during the build; it did not fail compilation.
- Docker builds produced local images only. Local Gitleaks and image vulnerability scanners were unavailable; the exact PR head later passed GitHub's full-history secret scan and both configured Trivy image gates.
- All PostgreSQL integration used a dedicated closure database. Existing project databases and containers were not migrated, stopped, or removed.
- GitHub PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10) at `6cc77496e728b0b5ef071fef149226c5a25acfa2` passed its complete CI run [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539), including PostgreSQL integration, Chromium product journey, API restart persistence, both container runtime health checks, and high/critical Trivy gates.
