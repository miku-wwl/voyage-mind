# Security validation — 2026-12-08

## Passed evidence

- `pip-audit` scanned the locked Python dependency export and found no known vulnerabilities.
- `pnpm audit --registry=https://registry.npmjs.org --audit-level high` found no known high-severity npm vulnerabilities.
- Docker build contexts exclude nested `.env*` files and `secrets/` directories.
- Provider responses and identifiers are sanitized before application state/evidence persistence; the test suite covers token/header/password patterns and duplicate-request protection.
- No user credential was printed, committed, or sent to GitHub from this closure. DeepSeek was accessed only via read-only API preflight.

The first full-history Gitleaks run flagged four hard-coded sanitizer-test literals introduced in commit `a843944` (two test values matched GitHub PAT/AWS key patterns). They were test fixtures, not user credentials. The current test now constructs those fixture values at runtime, and `.gitleaksignore` records only those four exact historical finding fingerprints; no path-wide or rule-wide suppression is used.

## Not run / still required

- Trivy, Grype, and Syft are not installed in the local environment. The corrected full-history Gitleaks run and current container image scan are pending GitHub CI.
- The earlier v0.5.0 Docker Scout result reported eight low-severity OS package findings with no scanner-provided fixed version. It is historical and is not a scan of the images built for this closure.
- The ledger hash chain is not a substitute for independent signed audit storage.

The CI workflow now pins verified official action commits, including [checkout v7.0.1](https://github.com/actions/checkout/blob/main/CHANGELOG.md), [setup-python v7.1.0](https://github.com/actions/setup-python/releases), [setup-node v7.2.0](https://github.com/actions/setup-node/releases), and [upload-artifact v7.0.2](https://github.com/actions/upload-artifact/commits). GitHub CI must still pass on the published branch before the repository publication gate closes.
