# Development

## Toolchain

- Python 3.13.9 with the locked environment in backend/uv.lock.
- Node.js 26.5.0 and pnpm 12.23.0 with frontend/pnpm-lock.yaml.
- Docker Compose v2 and Git.
- uv 0.13.13 for the repository CI and container builds.

Do not place provider keys in frontend variables or committed files. The default settings use the fixture model and a zero model budget.

## Run and check

From the repository root:

    docker compose up --build --wait

Run the maintained checks. The frontend command first checks Prettier formatting, then runs Knip, ESLint, browser tests, and the production build:

    python tools/voyagemind.py backend
    python tools/voyagemind.py frontend
    python tools/voyagemind.py regression

The formatting gate is also available on its own:

    cd frontend
    pnpm install --frozen-lockfile
    pnpm format:check

Frontend CI also runs Knip to catch unused files, exports, and dependencies:

    cd frontend
    pnpm install --frozen-lockfile
    pnpm knip

The full regression command uses an isolated disposable PostgreSQL container for database tests. It does not use the product database. Focused reliability exercises are available as:

    python tools/voyagemind.py lab queue
    python tools/voyagemind.py lab lease
    python tools/voyagemind.py lab hang
    python tools/voyagemind.py lab checkpoint
    python tools/voyagemind.py lab budget

Each lab binds PostgreSQL to loopback, uses a temporary filesystem, fixture execution, and a zero model budget. The runner checks its ownership label before stopping the container.

## Research archive checks

Verify the immutable source inventory and recoverable Git objects:

    python tools/voyagemind.py archive verify
    python tools/voyagemind.py archive list --prefix research/

See [Archive and recovery](ARCHIVE.md) for the fixed source commit and safe file restoration.

## CI

The required workflow retains its existing security and product status checks. It runs locked dependency installation, Ruff, mypy, Python and frontend audits, PostgreSQL migration and regression tests, frontend tests and production build, real Chromium, restart persistence, container health, and HIGH/CRITICAL Trivy scans.

The locked environment uses Trail of Bits' temporary `meteorjson` compatibility fork for transitive `orjson` imports because upstream `orjson` has unpatched issues ([CERT/CC VU#691395](https://kb.cert.org/vuls/id/691395)). The fork's stated maintenance window ends 2027-05-31; plan migration to the standard-library `json` or `pydantic_core` before that date. CI confirms the upstream distribution is absent, the compatibility import resolves to `meteorjson`, then audits the installed locked environment.

Historical Product and Learning Manifest checks run from a separate checkout of immutable commit 69c20a9ec6167f2f309b5da6a8e8035888205470. This preserves the original 269-asset product scope and 57-entry learning scope without retaining those source trees in the maintained checkout. The current archive index separately verifies each removed Git blob against that fixed source. Historical usage reconciliation also reads its source and result bytes from that fixed Git archive; its current working copies remain tracked temporarily but are no longer importer inputs.
