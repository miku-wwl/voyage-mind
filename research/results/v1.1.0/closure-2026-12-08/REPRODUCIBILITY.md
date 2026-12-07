# Reproducibility record — 2026-12-08

## Source and data

- Baseline: `main` at `165178fefa16e2f748926755ae39dc338dc28f6a` (verified fetched before work).
- Closure source checkpoint: `a8439444c89c1aaaeb88cca83fa76e4d7c00d0fb`.
- CPU protocol: `../closure-2026-12-07/CPU_POLICY_LEARNING_V2_PROTOCOL.json`.
- CPU source SHA: `a8439444c89c1aaaeb88cca83fa76e4d7c00d0fb`.
- Dataset: `planning-research-v2`, SHA-256 `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d`.
- Seeds: `20261207`, `20261208`, `20261209`.
- Mode: CPU-only deterministic simulator; zero model calls, zero AWS calls, no held-out split.
- Final verified candidate: PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10), head `6cc77496e728b0b5ef071fef149226c5a25acfa2`; GitHub Actions run [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539) passed all required jobs. The PR remains open and unmerged.
- Full local backend regression after cross-platform manifest digest correction: `217 passed`; GitHub CI independently passed the PostgreSQL, browser restart, container runtime, secret scan, and Trivy gates.

## Commands and observed checks

The raw policy output is `CPU_POLICY_LEARNING_V2.json`. Local code acceptance is recorded in `LOCAL_RUNTIME_VALIDATION.md`; browser journeys and restart persistence are summarized in `E2E_RUN_SUMMARY.json` with 21 screenshots retained under `browser-evidence/`.

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
uv run --frozen python -m scripts.run_cpu_policy_learning_replicates --output ..\research\results\v1.1.0\closure-2026-12-08\CPU_POLICY_LEARNING_V2.json
Set-Location D:\workshop\dec\voyage-mind
uv run --project backend --frozen python backend/scripts/build_research_evidence_manifest.py --check
```

The command that previously attempted `..\..\research` from `backend` resolved outside the repository. Its result was copied into the correct repository evidence folder and hash-checked; the external duplicate remains an unresolved local cleanup artifact because the shell cleanup action was rejected. Use the `..\research` path above for future runs.

## Historical records

The legacy `research/results/v1.1.0/SHA256SUMS.txt` was preserved. The unified `research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json` reports exact worktree matches, Git-blob matches, and the two known historic mismatches instead of silently rewriting prior checksum history.
