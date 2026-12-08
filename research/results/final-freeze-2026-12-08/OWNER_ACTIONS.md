# Owner Actions

Only the following external actions remain. Code, reports, local tests, and local package preparation stay with the project team.

## 1. Sign in so the authorized single-finding review can proceed

- **Why:** PR #13's GitGuardian check fails on finding 33046154, pointing to historical commit `ec8b080a3efdfd59dcc131d5a304a037d6693d49`, path `backend/tests/test_gate_e_protocols.py`.
- **Prepared evidence:** The source context is a redaction unit test and the current test constructs a clearly synthetic fixture. This does not establish the detector, provenance, current occurrence, validity, or whether the historical value came from a real account. No live service access was attempted and history remains unchanged.
- **Action:** Sign in to the [GitGuardian dashboard](https://dashboard.gitguardian.com/) and return control. The incident will then be reviewed against the finding ID, detector, historical/current occurrence, credential provenance, validity, test context, and account-use indicators. No disposition will be chosen unless evidence supports the official single-incident reason. If the credential cannot be ruled out, it remains an incident requiring the account owner's revoke/rotation process.
- **Unblocks when:** A supported official disposition is recorded for this finding and a refreshed GitGuardian check on the exact PR head succeeds.
- **Impact:** PR #13 stays open; no merge or v2.0.0 publication occurs until the required security check passes.

## 2. Authenticate the authorized Docker Hub account

- **Why:** Docker Credential Helper stores username `minglai`, but active credential validity and Namespace write permission are unverified.
- **Prepared evidence:** Existing public v1.0.0 manifests are readable. The candidate backend and frontend were built locally from validated source `8b657a8ad8488fd61e427bc10c89c94ade448ed1`; the isolated fixture-mode Compose health check, Chromium journey, API restart/persistence check, and candidate CI image scans passed. No image was pushed and no registry digest exists.
- **Action:** After the normal security merge and exact-main acceptance, attempt the authorized v2.0.0 push using the stored credential. If Docker reports an authentication error, complete `docker login --username minglai` in a user-controlled PowerShell. Do not send credentials in chat.
- **Unblocks when:** The Docker Hub accepts the authorized push to `minglai/voyagemind-backend` and `minglai/voyagemind-frontend`, confirming namespace write permission.
- **Impact:** Required for the approved `v2.0.0` image push, pull-by-digest, and public Compose smoke after main and security gates pass. Local candidate build and runtime evidence are already prepared.

## 3. Close AWS historical billing separately

- **Why:** The conservative historical estimate is USD 0.051583, including USD 0.011583 of unknown usage.
- **Prepared evidence:** AWS read-only identity access is available. The Cost Explorer API was not queried because AWS charges USD 0.01 per request; no Bedrock inference or persistent cloud resource was created, and the USD 1 protected reserve was untouched.
- **Action:** Review the historical period in the free AWS Billing/Cost Explorer console or provide an existing bill/export. Do not enable inference, change billing settings, or create resources.
- **Unblocks when:** The final billed amount and remaining uncertainty are recorded from account billing evidence.
- **Impact:** This is a separate accounting task and does not block the approved stable travel product release.

## Follow-up research — outside the stable product gate

- Native Agent Lightning optimization and GPU LLM weight training remain `DEFERRED_OR_BLOCKED`; no training environment or spend is authorized. A separate bounded plan accompanies the final delivery.
- Independent human blind review remains `NOT_EXECUTED`; a fresh sealed challenge set and independent reviewer are required before claiming it.
- These are required only for the original full research scope, which remains **PARTIAL_GO**. They do not block the user-approved v2.0.0 stable product release.
