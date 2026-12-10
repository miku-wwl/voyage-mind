# Development and validation

## Pinned toolchain

- Python `3.13.9`; dependency resolution is locked by `backend/uv.lock`.
- Node.js `26.5.0` from `.nvmrc`; `frontend/package.json` pins pnpm `12.23.0`; dependencies are locked by `frontend/pnpm-lock.yaml`.
- Backend container builds use `python:3.13.9-slim-trixie`; frontend container builds use `node:26.5.0-bookworm-slim`.
- Both application images run on the same digest-pinned `gcr.io/distroless/cc-debian13:nonroot` base. The PostgreSQL deployment starts from the digest-pinned official `18.7-alpine` image. It uses Alpine's pinned `su-exec` package to drop privileges at startup.
- uv `0.13.13` is installed by the backend container build and CI.

## Local services

For the default setup, use `docker compose up --build` from the repository root. It starts PostgreSQL, waits for its health check, runs Alembic migrations in the backend entrypoint, then starts the API and frontend. The UI is at <http://127.0.0.1:4173>; API docs are at <http://127.0.0.1:4173/api/docs>. Data lives in the named `voyagemind_postgres_data` volume.

To run services separately, provide a reachable PostgreSQL URL in `VOYAGEMIND_DATABASE_URL`, run migrations from `backend`, start Uvicorn on port 8000, then start the frontend Vite server. The frontend's `/api` proxy defaults to `http://127.0.0.1:8000`. Keep `VOYAGEMIND_MODEL_PROVIDER=FIXTURE_MODEL` and `VOYAGEMIND_MAX_COST_USD=0` for the no-cost mode. Never put a model key in frontend variables.

The backend provider adapter supports `FIXTURE_MODEL`, `OPENAI_COMPATIBLE`, `DEEPSEEK_API`, `LOCAL_MODEL`, and `AWS_BEDROCK` without separate agent runtimes. DeepSeek uses the official API endpoint, `DEEPSEEK_API_KEY`, and non-thinking mode. AWS Bedrock uses the normal Boto3 credential chain and `VOYAGEMIND_AWS_REGION`; do not bake credentials into an image. Any live provider requires positive per-run and shared-batch caps plus a versioned token price card. Provider cost figures are estimates from reported token usage; they are not provider-confirmed invoices.

## Checks

From the repository root, use the maintained entry points.

| Task | Command |
|---|---|
| Start the source-build stack | `python tools/voyagemind.py up` |
| Run backend static or frontend checks | `python tools/voyagemind.py backend` or `python tools/voyagemind.py frontend` |
| Full local regression in disposable PostgreSQL | `python tools/voyagemind.py regression` |
| Verify evidence or recover original bytes | `python tools/voyagemind.py evidence` or `python tools/voyagemind.py recover verify` |
| Run a focused reliability lab | `python tools/voyagemind.py lab checkpoint` |
| Measure a dedicated fixture stack | `python tools/voyagemind.py benchmark http://127.0.0.1:4173 fixture-latency.json` |
| Verify downloaded release checksums | `python tools/voyagemind.py release-verify downloaded-assets` |

The command groups call the existing test and archive programs. Historical runners remain at their documented entry points in the [research index](research/RESEARCH_INDEX.md).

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

The pinned application runtime base includes Debian libc6 `2.41-12+deb13u6`, the version that fixes CVE-2026-136270 in Debian 13. The PostgreSQL service retains the 18.7 engine version and uses the official musl-based image. Upgrade existing deployments with a logical backup and restore into the new database. [Debian security advisory](https://security-tracker.debian.org/tracker/DSA-6693-1)

The backend CI environment includes and audits the browser extra. Five optional DSPy research tests require the separate `dspy` extra. Its historical lock resolves DiskCache 5.6.3. The [GitHub advisory](https://github.com/advisories/GHSA-w8v5-vhqr-4h9v) covers versions through 5.6.3 and lists no patched version. The advisory matters when an untrusted party can write a cache that the research process later opens. The standard CI environment and release image omit the extra.

For an authorized reproduction, clone the historical source in a separate working directory, create a private virtual environment under a dedicated local account, and give it a fresh owner-only temporary cache directory. Windows users can check the directory's ACL with `icacls`; on Unix use directory mode 0700. Set `DSPY_CACHEDIR` to that directory. The experiment disables DSPy response caches. Load only trusted pinned datasets, and discard the temporary cache after execution. Run a separate `uv export --locked --extra dspy --no-emit-project` and `pip-audit -r` over its exported lock before use. This procedure retains the advisory result and isolates the affected dependencies from the product runtime.
