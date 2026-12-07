# Reproducibility record — 2026-12-08

## Source and data

- Baseline for the original PR #10 work: `main` at `165178fefa16e2f748926755ae39dc338dc28f6a` (verified fetched before that work).
- Current `main` after PR #10: `8a8d18ced6f96445df1a832997555fc7fe633e2c`.
- Current research implementation checkpoint: `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139` (local branch; new PR/CI pending).
- CPU policy source checkpoint: `a8439444c89c1aaaeb88cca83fa76e4d7c00d0fb`.
- CPU protocol: `../closure-2026-12-07/CPU_POLICY_LEARNING_V2_PROTOCOL.json`.
- CPU source SHA: `a8439444c89c1aaaeb88cca83fa76e4d7c00d0fb`.
- Dataset: `planning-research-v2`, SHA-256 `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d`.
- Seeds: `20261207`, `20261208`, `20261209`.
- Mode: CPU-only deterministic simulator; zero model calls and zero AWS inference calls. The current browser E2E later processed the public `planning-research-v1` held-out split after the DSPy candidate was frozen; see `BROWSER_E2E_CURRENT.json`.
- PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10), head `6cc77496e728b0b5ef071fef149226c5a25acfa2`, was merged to main; GitHub Actions run [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539) passed its required jobs. The new research branch has not yet been pushed or run through CI.
- Backend regression at source `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139` on isolated `voyagemind_closure_test_20261208e`: `237 passed`; full Ruff, mypy (54 source files) and Alembic schema check passed. Do not point this verification command at the original product database.
- Current branch Chromium E2E passed on source `171208bb70b0943ab5b25ad2304579e013cfb6c9` in fresh isolated database `voyagemind_e2e_20261208`, Fixture Model, Simulated Data, and zero cost caps. Evidence summary is in `BROWSER_E2E_CURRENT.json`; 22 screenshots were generated locally under ignored `work/`.
- The E2E processed all 72 rows of public `planning-research-v1`, including its 24-row `held_out_test` split, with deterministic/fixture strategies after DSPy b2 was frozen. This is product regression evidence, not a blind or independent model evaluation, and it was not used for model or prompt selection.

## Commands and observed checks

The raw policy output is `CPU_POLICY_LEARNING_V2.json`. Local code acceptance is recorded in `LOCAL_RUNTIME_VALIDATION.md`; PR #10 browser journeys and restart persistence are summarized in `E2E_RUN_SUMMARY.json` with 21 baseline screenshots under `browser-evidence/`. Current research-branch browser evidence is summarized in `BROWSER_E2E_CURRENT.json`; that local run did not restart the API process.

## DSPy / GEPA live pilot

- Corrected-label run source SHA: `171208bb70b0943ab5b25ad2304579e013cfb6c9`.
- Dataset SHA: `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d`; target protocol: `explicit-text-constraints-v1`.
- Framework/model: DSPy 3.5.0 GEPA / DeepSeek `deepseek-flash`; conservative peak price card `deepseek-v4.1-flash-1017-peak-2026-12-08`.
- Run cap and batch cap: USD 0.10 each; maximum 20 optimizer requests and 52 frozen-validation requests; output limit 256 tokens; actual 10 + 52 requests.
- Baseline and candidate validation: 26 examples each, both `0.9201`; prompt unchanged; no held-out data or model-weight updates during DSPy. A separate later Fixture/deterministic E2E processed the public 24-case held-out split for product regression only.
- Corrected run estimate: USD 0.008940; cumulative DeepSeek estimate: USD 0.230264; reserved and unknown usage: USD 0.000000; 255-event cumulative ledger hash chain verified.
- Attempt artifacts are recorded in `DSPY_OPTIMIZATION_RESULTS.json`; the prior parameter failure and invalid-label exploratory run are retained there and must not be replayed.

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
uv run --frozen python -m scripts.run_cpu_policy_learning_replicates --output ..\research\results\v1.1.0\closure-2026-12-08\CPU_POLICY_LEARNING_V2.json
Set-Location D:\workshop\dec\voyage-mind
uv run --project backend --frozen python backend/scripts/build_research_evidence_manifest.py --check
```

Use a newly registered AgentRun and batch for every further DSPy call; finished or failed run IDs are never reused. Preparation requires a clean committed source SHA and writes a zero-call readiness artifact. Execution rechecks the exact artifact, current official model catalog, read-only balance cushion, project ledger chain, and run/batch caps before any model request. The one-time run identifiers are preserved as evidence but are not reproducible execution credentials.

## Historical records

The legacy `research/results/v1.1.0/SHA256SUMS.txt` was preserved. The unified `research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json` reports exact worktree matches, Git-blob matches, and the two known historic mismatches instead of silently rewriting prior checksum history.

## Gate E V5 disposition

The sole previously unexposed case was already run from source `422df525dfd94f231534e7b2af334d5522262ce1`. It produced 6 identified calls, USD `0.001608`, two completed arms, one Supervisor `RuntimeError`, and one blocked arm. The evidence hashes are in `GATE_E_V5_AUDIT.json`; the immutable result and CSV remain in `../`. A later clean-source preflight stopped on the historical batch ID before model-catalog, balance, or completion API calls. Do not replay this case.
