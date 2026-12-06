# Gate A v2 Follow-Up Validation

These checks validate the offline adapter correction and the repository at the follow-up source revision. They do not revalidate AWS Bedrock behavior; no live retry was made.

| Check | Result |
| --- | --- |
| Ruff on provider and focused provider tests | Passed |
| Mypy on backend app | Passed, 46 source files |
| Focused provider/budget tests | 25 passed |
| Full backend suite on isolated PostgreSQL 18.7 after Alembic upgrade | 147 passed, 3 skipped |
| Test database lifecycle | Temporary `tmpfs` database started and removed; no named volume or existing Compose service was changed |

The first full-suite invocation in this follow-up used environment variables that explicitly forced `FIXTURE_MODEL`; five settings tests intentionally constructing another provider then failed on the environment conflict. The invocation was corrected by removing those two overrides while keeping model cost caps at zero. The clean rerun produced the passing result above.

The pre-existing frontend result remains 76 tests passed across 11 files with a successful production build, from the prior committed source revision. No frontend source changed in this follow-up.
