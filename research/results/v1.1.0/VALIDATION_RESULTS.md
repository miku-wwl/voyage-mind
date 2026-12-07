# Gate A v2 Follow-Up Validation

These checks validate the offline adapter correction and the repository at the follow-up source revision. They do not revalidate AWS Bedrock behavior; no live retry was made.

| Check | Result |
| --- | --- |
| Ruff on provider and focused provider tests | Passed |
| Mypy on backend app | Passed, 46 source files |
| Focused provider/budget tests | 25 passed |
| Full backend suite on isolated PostgreSQL 18.7 after Alembic upgrade | 147 passed, 3 skipped |
| Test database lifecycle | Temporary `tmpfs` database started and removed; no named volume or existing Compose service was changed |
| Docker image for source `8c5b469` | Built locally; OCI revision/version labels verified |
| Runtime image smoke | `langchain-aws 1.10.0`, `boto3 1.44.19`; DSPy and diskcache are absent from the runtime image |
| Docker Scout | 0 Critical, 0 High, 0 Medium, 8 Low across glibc (7) and OpenSSL (1); no fixes reported |

The first full-suite invocation in this follow-up used environment variables that explicitly forced `FIXTURE_MODEL`; five settings tests intentionally constructing another provider then failed on the environment conflict. The invocation was corrected by removing those two overrides while keeping model cost caps at zero. The clean rerun produced the passing result above.

The pre-existing frontend result remains 76 tests passed across 11 files with a successful production build, from the prior committed source revision. No frontend source changed in this follow-up.

The lockfile did not change in this follow-up. The prior dependency audit found two duplicate findings for the existing optional `diskcache 5.6.3` package (PYSEC-2026-2447) without a fixed version; it is not installed in the runtime image.

## CPU contextual policy pilot source

The dated LinUCB protocol correction was committed as `c5853715ee1ac872c048fa893dd17356c1032417`. After that source commit, Ruff passed, Mypy reported no issues across 46 backend application files, the focused policy suite passed 7 tests, and the full backend suite passed 161 tests with 3 skipped in 26.91 seconds. The formal offline runner then completed successfully from the clean source commit and produced the separately hashed `CPU_POLICY_LEARNING_PILOT.json` artifact. A first, pre-correction runner invocation aborted before executing any scenario because a TRAIN task had no dates; the correction and its effect are documented in the registered protocol.

The Agent Lightning native-rollout probe is separately preregistered. Its execution result will be appended only after the isolated WSL run completes; it is not represented by these backend test results.
