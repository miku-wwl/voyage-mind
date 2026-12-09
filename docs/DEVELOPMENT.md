# Development and validation

## Pinned toolchain

- Python `3.13.9`; dependency resolution is locked by `backend/uv.lock`.
- Node.js `26.5.0` from `.nvmrc`; `frontend/package.json` pins pnpm `12.23.0`; dependencies are locked by `frontend/pnpm-lock.yaml`.
- Backend container builds use `python:3.13.9-slim-trixie`; frontend container builds use `node:26.5.0-bookworm-slim`.
- Both application images run on the same digest-pinned `gcr.io/distroless/cc-debian13:nonroot` base. Compose and CI use PostgreSQL `18.7-bookworm`.
- uv `0.13.13` is installed by the backend container build and CI.

## Local services

For the default setup, use `docker compose up --build` from the repository root. It starts PostgreSQL, waits for its health check, runs Alembic migrations in the backend entrypoint, then starts the API and frontend. The UI is at <http://127.0.0.1:4173>; API docs are at <http://127.0.0.1:4173/api/docs>. Data lives in the named `voyagemind_postgres_data` volume.

To run services separately, provide a reachable PostgreSQL URL in `VOYAGEMIND_DATABASE_URL`, run migrations from `backend`, start Uvicorn on port 8000, then start the frontend Vite server. The frontend's `/api` proxy defaults to `http://127.0.0.1:8000`. Keep `VOYAGEMIND_MODEL_PROVIDER=FIXTURE_MODEL` and `VOYAGEMIND_MAX_COST_USD=0` for the no-cost mode. Never put a model key in frontend variables.

The backend provider adapter supports `FIXTURE_MODEL`, `OPENAI_COMPATIBLE`, `DEEPSEEK_API`, `LOCAL_MODEL`, and `AWS_BEDROCK` without separate agent runtimes. DeepSeek uses the official API endpoint, `DEEPSEEK_API_KEY`, and non-thinking mode. AWS Bedrock uses the normal Boto3 credential chain and `VOYAGEMIND_AWS_REGION`; do not bake credentials into an image. Any live provider requires positive per-run and shared-batch caps plus a versioned token price card. Provider cost figures are estimates from reported token usage; they are not provider-confirmed invoices.

## Checks

Run each block from the repository root.

```powershell
Set-Location backend
uv run --frozen ruff check app tests
uv run --frozen mypy app
uv run --frozen pytest -q
```

PostgreSQL integration tests need the test database configured through `VOYAGEMIND_TEST_DATABASE_URL`; CI supplies a fresh PostgreSQL 18 service and applies Alembic migrations first.

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm lint
pnpm test
pnpm build
node --check scripts/e2e.mjs
```

The end-to-end journey is run by CI with real Chromium against a production frontend build and PostgreSQL-backed API. It creates and replans trips, checks persisted SSE/tool events, exercises an infeasible request, saves places and preferences, edits settings, runs the 30-case fixture evaluation, checks the mobile overview width, and saves screenshots as a CI artifact. Browser evidence is intentionally not committed to the repository.

## CI and security

`.github/workflows/ci.yml` runs Gitleaks for the workflow's event range in a full-history checkout, Ruff, mypy, Python and JavaScript dependency audits, frontend lint/tests/build, PostgreSQL integration tests, the browser flow, restart persistence checks, product and learning manifest checks, Docker image builds, and HIGH/CRITICAL Trivy image scans. GitHub Actions are pinned to commit SHAs. The workflow uses fixtures and has no live model or cloud credentials.

The backend CI environment includes and audits the browser extra. Five optional DSPy research tests require the separate `dspy` extra. The historical locked DSPy environment depends on DiskCache 5.6.3, which has an open [PyPA advisory](https://github.com/pypa/advisory-database/blob/main/vulns/diskcache/PYSEC-2026-2447.yaml). Reproduce those tests only in an isolated research environment with a fresh, private cache. The standard CI environment and release image omit that extra.
