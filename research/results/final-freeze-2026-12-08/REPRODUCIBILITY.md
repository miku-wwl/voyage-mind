# Reproducibility Guide

## Source and evidence

- Repository: <https://github.com/miku-wwl/voyage-mind>
- Candidate branch: `research/final-critical-path` (PR #13; not yet merged).
- Release scope: owner-approved stable product v2.0.0, pending security, merge, exact-main CI, container, and publication checks. The original full research scope remains PARTIAL_GO.
- Main SHA at the final publication check: `77bc958b34ab2f7d46343c7923b7137c2292b783`.
- Clean-checkout implementation source: `8b657a8ad8488fd61e427bc10c89c94ade448ed1` (PR #13; documentation/manifest updates may advance the branch without changing application code).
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

The independent clean checkout installed the locked extras, applied migrations to a new dedicated PostgreSQL database, and passed **321 tests with 0 skips**. The isolated database was `voyagemind_final_verified_20261208` on the dedicated test PostgreSQL container; no product database was selected. Set `VOYAGEMIND_DATABASE_URL` and `VOYAGEMIND_TEST_DATABASE_URL` to the same disposable database URL before running migrations and tests. Keep the default application model in Fixture mode and paid model caps at zero. Do not set a global model-mode override when unit tests construct provider-specific `Settings` values. A skip is not a pass; check the exact CI job and local optional dependency before relying on optional paths.

From `frontend/`, use `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm test`, and `pnpm build`. The independent clean checkout passed lint, 76/76 tests, and production build. The real Chromium journey and API-restart persistence check also passed locally and in the PR workflow. The latest remotely checked PR snapshot before the current release-metadata changes is [run 48029095499](https://github.com/miku-wwl/voyage-mind/actions/runs/48029095499) on candidate `ca31d6356e94a4f0ea95f9451540437446ac79e8`: Secret scan and core CI passed, GitGuardian failed. Current version, README, report, and expanded-manifest changes need fresh exact-head checks. This is not a main-branch run.

## Default zero-cost application

From the repository root, run `docker compose up --build` and open `http://127.0.0.1:4173`. Default mode is Fixture Model, simulated travel data, and USD 0 model budget. PostgreSQL migrations run through the backend entrypoint. Do not add a live provider key or positive model caps unless a separately authorized study requires it.

## Evidence manifest

From the repository root:

```powershell
uv run --project backend python backend/scripts/build_research_evidence_manifest.py --check
```

The manifest scope covers Git-tracked files under all `research/` and `manual/` directories, the manifest generator, and all paths in the preserved legacy checksum file. The manifest contains 269 assets, including 207 result files, four protocols, two research scripts, and 47 textbook files, plus required source/reference assets. It includes the 27 earlier omissions in results v1.0.0, v1.2.0, v1.3.0, and protocols. Generated manifest outputs, caches, untracked files, local databases, and archives are excluded. Every current local path and canonical hash matches and no local Markdown links are missing; the final isolated-checkout `--check` remains pending. The current digest is in `research/manifest/SHA256SUMS.txt`. Fifty-two legacy entries have historical path commit/blob evidence; two historical checksum mismatches remain explicitly unverified.

## Textbook build

From the repository root, after the candidate source commit is checked out:

```powershell
uv run --project backend python manual/build_textbook.py --output "C:\path\to\VoyageMind_AI_Agent_Engineering_CN.pdf"
```

The script includes the source revision on the front page. The final candidate PDF was rebuilt from a clean checkout, rendered to 27 A4 pages, and all pages were visually reviewed; its SHA-256 is `0eac78103b03d9ab527e8b269550539ddf7dcd3095d38b39ed9ce65f4b90d49d`. The PDF is a local output unless it is actually attached to a verified GitHub release.

## Cost and publication boundaries

The historical research ZIP is built from the Git-tracked candidate source and evidence tree; rebuild it from the final release source after exact main verification. Research results preserve original partials and the final six-task result. API token-price estimates are not provider invoices. AWS final billing is pending; the Cost Explorer API was not queried because it charges USD 0.01 per request. The candidate is not merged; no v2.0.0 Docker Hub image, GitHub Release, release-asset download verification, or exact-main CI exists. See `OWNER_ACTIONS.md` for the remaining external steps.
