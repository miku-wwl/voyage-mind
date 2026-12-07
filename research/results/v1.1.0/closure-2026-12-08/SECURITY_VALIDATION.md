# Security validation — 2026-12-08

## Passed evidence

- `pip-audit` scanned the locked Python dependency export and found no known vulnerabilities.
- `pnpm audit --registry=https://registry.npmjs.org --audit-level high` found no known high-severity npm vulnerabilities.
- Docker build contexts exclude nested `.env*` files and `secrets/` directories.
- Provider responses and identifiers are sanitized before application state/evidence persistence; the test suite covers token/header/password patterns and duplicate-request protection.
- No user credential was printed, committed, or sent to GitHub from this closure. DeepSeek was accessed only via read-only API preflight.
- GitGuardian Security Checks passed on the PR.
- Full-history Gitleaks passed in GitHub CI on the final candidate head after the precise historical fixture findings were handled as described below.
- Trivy passed for both CI-built application images with blocking severities `HIGH,CRITICAL`; this does not claim that lower-severity findings are absent.

The first full-history Gitleaks run flagged four hard-coded sanitizer-test literals introduced in commit `a843944` (two test values matched GitHub PAT/AWS key patterns). They were test fixtures, not user credentials. The current test now constructs those fixture values at runtime, and `.gitleaksignore` records only those four exact historical finding fingerprints; no path-wide or rule-wide suppression is used.

## Scope and remaining limits

- Gitleaks, Trivy, Grype, and Syft were not installed locally. GitHub CI supplied the full-history Gitleaks and configured Trivy evidence; Grype and Syft were not run.
- The earlier v0.5.0 Docker Scout result reported eight low-severity OS package findings with no scanner-provided fixed version. It is historical and is not a scan of the images built for this closure.
- The ledger hash chain is not a substitute for independent signed audit storage.

The CI workflow pins verified official action commits, including [checkout v7.0.1](https://github.com/actions/checkout/blob/main/CHANGELOG.md), [setup-python v7.1.0](https://github.com/actions/setup-python/releases), [setup-node v7.2.0](https://github.com/actions/setup-node/releases), and [upload-artifact v7.0.2](https://github.com/actions/upload-artifact/commits). PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10) and CI run [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539) passed; the PR remains open and unmerged.
