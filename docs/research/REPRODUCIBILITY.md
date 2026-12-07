# Reproducing the v1.0.0 Baseline

## Frozen provenance

| Artifact | Value |
| --- | --- |
| VoyageMind v1.0.0 main source | `2ab3ed80cb870af002c64f970395d3222b1ea782` |
| v1.0.0 release tag target | `43c71711281d2bfcd38fb93eb9ca77c3cbf37938` |
| planning run source | `ff08b5e767871cded65a774e40c5b834b5d1326f` |
| planning dataset | `planning-research-v2` |
| dataset SHA-256 | `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d` |
| reward version | `voyagemind-reward-v1` |
| archived research snapshot | `temp-temp` commit `def8fc7953ad458b678522afb97a41990afd5968` |
| original closure ZIP SHA-256 | `36a71493801e073b5f33d631f57aaa39ff1d2236c6a5c16bce15a44c99642d59` |

Scenario-level CSV/JSON exports, ten raw TRAIN/VALIDATION run exports, the strategy-comparison export, experience/policy summaries, and the dataset manifest are retained in [`research/results/v1.0.0`](../../research/results/v1.0.0/README.md). Its `SHA256SUMS.txt` covers every file in that directory except the checksum file itself. The full 135-entry original archive manifest was independently verified against the fixed `temp-temp` snapshot.

## Re-run the offline planning smoke

From the `backend` directory, with the locked project environment installed:

```powershell
python -m scripts.evaluate_planning_research `
  --dataset planning-research-v2 `
  --split VALIDATION `
  --strategy both `
  --output-dir ..\work\planning-research-v2-validation
```

This local command runs the deterministic baseline and fixture agent only. It makes no model API call and does not reproduce the archived five-strategy API run group or its original run IDs. The raw original run exports remain the evidence for those runs. Do not select `HELD_OUT_TEST` for tuning or report it as an independent blind evaluation.

## Integrity checks

From the repository root:

```powershell
Get-FileHash backend\app\evaluation\datasets\planning-research-v2.json -Algorithm SHA256
Get-Content research\results\v1.0.0\SHA256SUMS.txt
```

The dataset hash must match the manifest above. Verify every result-file entry in `SHA256SUMS.txt` before using the retained exports. The original complete archive, including image-build and stage evidence, is kept separately; this compact result set intentionally excludes container binaries, screenshots, local Compose overrides, and nested ZIP files.

## v1.1.0 Phase 0 regression preflight

The Phase 0 repair and readiness supplement are recorded in source commit `d2efb07c7eb95e0fb5eef4bc6a9ab8e6d38fb654` on `research/v2.0-phase0`.

The supplemental `agent-readiness-v1` dataset is independently authored and not blind (`blind_test: false`). Its SHA-256 is `56436e5f086c8da09077b494876eca53679dc2977c0d395db2b622e356967e2a`. Two dimensions have offline fixture regression coverage (memory precedence and context relevance); adversarial tool content still requires live LLM evaluation, and stale/incomplete provider data still requires live-data evaluation. Their statuses remain explicitly untested.

With PostgreSQL 18 available, set `VOYAGEMIND_DATABASE_URL` and `VOYAGEMIND_TEST_DATABASE_URL` to a disposable database. From `backend`, apply migrations and run the suite:

```powershell
uv run alembic -c alembic.ini upgrade head
uv run pytest -q
uv run ruff check app scripts tests
uv run mypy app
```

Keep the model provider at the default `FIXTURE_MODEL` and both `VOYAGEMIND_MAX_COST_USD` and `VOYAGEMIND_MAX_BATCH_COST_USD` at `0`. The initial v1.1.0 preflight passed 119 backend tests, including the three PostgreSQL integration tests, plus Ruff and Mypy. The frontend had 76 passing tests and a successful production build. These are offline/engineering checks; they do not pass Gate A or count as live model results. See [the preflight record](v1.1.0-preflight.md) for the exact status boundary.

## v1.1.0 zero-cost tool-calling harness

The private runner at `backend/scripts/run_live_tool_calling_smoke.py` checks the preregistered five-case dataset hash (`272cbe192658c9cf72dc2387c546b2708d3daea387f2e8372800a30e06bf6a82`) before either mode. It defaults to Fixture mode, which requires the fixture provider and zero model cost caps. A diagnostic run can be repeated with a disposable PostgreSQL database after applying migrations:

```powershell
$env:VOYAGEMIND_DATABASE_URL = "postgresql+psycopg://<user>:<password>@127.0.0.1:<port>/<database>"
uv run alembic -c alembic.ini upgrade head
uv run python -m scripts.run_live_tool_calling_smoke --mode fixture
```

The default output is a unique JSON file under ignored `work/`. It records `OFFLINE_FIXTURE` and `live_model_validation: NOT_TESTED`; do not count it as a Gate A result. Live mode fails closed unless the source tree is committed and clean, the user-approved batch amount is passed explicitly, the provider/model/price card match the protocol, and per-run, batch, output, step, and tool-call caps are in range. The live CLI is not permission to spend; it only enforces an explicit approval already obtained from the user. The USD 1.00 smoke ceiling remains part of any larger cumulative API budget approval.

The follow-on backend suite passed 135 tests against isolated PostgreSQL after the harness and provider-contract test changes; Ruff and Mypy also passed. The frontend was not changed by that harness work; its Phase 0 checks remain 76 passing tests and a successful production build. Live model validation remains `NOT_TESTED`.
