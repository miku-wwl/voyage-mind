# Reproducibility Guide

## Source and evidence

- Repository: <https://github.com/miku-wwl/voyage-mind>
- Candidate branch: `research/final-critical-path` (PR #13; not yet merged).
- Main baseline at campaign start: `77bc958b34ab2f7d46343c7923b7137c2292b783`.
- The final live study's frozen candidate source is recorded in `LIVE_PROSPECTIVE_RESULTS_V1_FINAL.json`; its exact result hash is recorded in `EXPERIMENT_INDEX.json`.
- The six-task live evaluation is a completed, exposed one-time pilot. Do not rerun it as if it were a fresh or blind evaluation. Reproduce by reading and verifying its protocol, task, answer-key, amendment, partial-result, and final-result hashes.

## Locked local validation

Use Python 3.13.9 and Node.js 26.5.0 as pinned in `docs/DEVELOPMENT.md`. From `backend/`:

```powershell
uv run --locked pytest -q
uv run --locked ruff check app tests scripts
uv run --locked --extra dspy pytest -q tests/test_research_architecture.py -k dspy
uv run --locked pytest -q tests/test_agent_lightning_live_trace.py
uv run --locked pytest -q tests/test_browser_control.py tests/test_mcp_server.py
```

The campaign's locked full backend suite passed 319 tests with zero skips after migrations on a newly created, dedicated PostgreSQL test database. Set `VOYAGEMIND_DATABASE_URL` and `VOYAGEMIND_TEST_DATABASE_URL` to the same disposable database URL before running the migrations and test command. Keep the default application model in Fixture mode and leave paid model caps at zero. Do not set a global model-mode override when running unit tests that construct their own provider-specific `Settings` values. A test skip is not interpreted as a pass; check the exact CI job and local optional dependency before relying on optional paths.

From `frontend/`, use `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm test`, and `pnpm build`. CI runs the PostgreSQL-backed Chromium flow and API restart persistence check. The exact candidate GitHub Actions run is the authority for the pushed PR head; it is not a main-branch run.

## Default zero-cost application

From the repository root, run `docker compose up --build` and open `http://127.0.0.1:4173`. Default mode is Fixture Model, simulated travel data, and USD 0 model budget. PostgreSQL migrations run through the backend entrypoint. Do not add a live provider key or positive model caps unless a separately authorized study requires it.

## Evidence manifest

From the repository root:

```powershell
uv run --project backend python backend/scripts/build_research_evidence_manifest.py --check
```

The manifest scope consists of Git-index tracked research assets, final-freeze records, and the textbook source/diagram/build tree. Python caches, untracked files, local database files, and archives are excluded. A clean-checkout verification is required before treating the manifest as portable.

## Textbook build

From the repository root, after the candidate source commit is checked out:

```powershell
uv run --project backend python manual/build_textbook.py --output "C:\path\to\VoyageMind_AI_Agent_Engineering_CN.pdf"
```

The script includes the source revision on the front page. Render every page for review before publishing. The PDF is a local output unless it is actually attached to a verified GitHub release.

## Cost and publication boundaries

Research result files preserve the original partials and final six-task result. API token-price estimates are not provider invoices. AWS final billing is pending. The current candidate is not merged; a GitHub Release, Docker Hub candidate image, release asset download verification, and final-main CI do not exist yet. See `OWNER_ACTIONS.md` for the external steps required to continue publication.
