# Owner Actions

Only the following external actions remain. Code, reports, local tests, and local package preparation stay with the project team.

## 1. Review GitGuardian finding 33046154

- **Why:** PR #13's GitGuardian check fails on historical commit `ec8b080a3efdfd59dcc131d5a304a037d6693d49`, path `backend/tests/test_gate_e_protocols.py`.
- **Prepared evidence:** The value is used by a unit test that feeds a synthetic authorization string to the redaction function and asserts the value is removed. The current test now constructs an explicit synthetic placeholder. The historical commit is unchanged. No provider/runtime use was found in the test context.
- **Action:** Sign in to the [GitGuardian dashboard](https://dashboard.gitguardian.com/), open finding **33046154**, verify detector/provenance/current occurrence and decide whether it is a test credential. If confirmed synthetic, use the narrow test-credential/false-positive disposition with the evidence above. If validity cannot be ruled out, treat it as a real incident and follow the organization's revoke/rotate procedure. Do not test it against a service.
- **Unblocks when:** The finding has an authorized disposition and the refreshed GitGuardian check on PR #13 passes.
- **Impact:** Until then, keep PR #13 open and do not create a release tag or merge.

## 2. Authenticate the authorized Docker Hub account

- **Why:** Docker CLI is not logged in; push permission for `minglai` is unverified.
- **Prepared evidence:** Existing public v1.0.0 manifests are readable. The candidate backend and frontend were built locally from validated source `8b657a8ad8488fd61e427bc10c89c94ade448ed1`; the isolated fixture-mode Compose health check, Chromium journey, API restart/persistence check, and candidate CI image scans passed. No image was pushed and no registry digest exists.
- **Action:** In a user-controlled terminal, run `docker login --username minglai` and complete the registry's normal authentication. Do not send credentials in chat.
- **Unblocks when:** `docker info` reports the authenticated account and repository push permission is confirmed.
- **Impact:** Required for the `v2.0.0-rc.1` candidate image push, pull-by-digest, and public Compose smoke after main and security gates pass. Local candidate build and runtime evidence are already prepared.

## 3. Arrange independent blind human review

- **Why:** No independent reviewer completed scoring, and the prior answer map is public.
- **Prepared evidence:** Existing packet and score-sheet formats are retained; the final results and limitations are indexed.
- **Action:** Assign an independent reviewer and provide a new challenge set with a sealed answer key and hidden strategy mapping. Do not use the already public V1.1 answer map as blind material.
- **Unblocks when:** The reviewer returns a dated, independently completed score sheet tied to the new set's hashes.
- **Impact:** Required for the original full v2.0.0 research scope; it does not invalidate the completed bounded pilot.

## 4. Verify the AWS final bill

- **Why:** Historical conservative AWS estimate is USD 0.051583, with USD 0.011583 unknown.
- **Prepared evidence:** No new Bedrock inference, no persistent cloud resource, and the USD 1 protected reserve was not touched.
- **Action:** Review the final account bill/Cost Explorer period for the historical usage and reconcile the unknown amount. Do not enable inference or alter billing controls as part of this review.
- **Unblocks when:** The final billed amount and remaining uncertainty are documented by the account owner.
- **Impact:** Closes cost reporting; does not change the DeepSeek token estimate.

## 5. Authorize advanced training only if it remains in scope

- **Why:** Native Agent Lightning optimization and LLM weight training were not executed; the inspected official path depends on VERL/vLLM and GPU infrastructure.
- **Prepared evidence:** One real native local-controller rollout is recorded, with `training_eligible=false`, `is_train=false`, one reward event, and no optimizer step. CPU LinUCB is a separate synthetic policy experiment.
- **Action:** If pursuing training, authorize a compatible model, dataset/trajectory release, GPU/WSL or other supported environment, and a bounded cost ceiling before provisioning anything.
- **Unblocks when:** The required model/trajectory and compute approvals are explicit and the execution plan is frozen.
- **Impact:** Required for the original advanced-training gate; no such environment is created under current authorization.
