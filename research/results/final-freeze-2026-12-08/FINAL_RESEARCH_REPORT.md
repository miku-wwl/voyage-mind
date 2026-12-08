# VoyageMind Final Research Report

**As of:** 2026-12-08 (Pacific/Auckland)

**Candidate branch:** `research/final-critical-path`

**Main baseline:** `77bc958b34ab2f7d46343c7923b7137c2292b783`
**Pull request:** [#13](https://github.com/miku-wwl/voyage-mind/pull/13), still open. This report describes the candidate and does not claim a merge or a published release.

## Executive assessment

VoyageMind's bounded agent-engineering research, including the final six-task prospective live pilot, is complete. Results include positive, negative, and non-estimable findings; they do not establish population-level generalization. The candidate implementation at source `8b657a8ad8488fd61e427bc10c89c94ade448ed1` passed a fresh clean-checkout backend, frontend, PostgreSQL, Chromium, restart-persistence, and local-container validation. The final PDF and evidence archive are prepared as local artifacts. GitGuardian finding 33046154 remains unresolved in the account, so PR #13 is not merged. No v2.0.0 release, research-candidate prerelease, or new Docker Hub image has been published.

The release decision is to keep the candidate scope at **v2.0.0-rc.1 — Agent Engineering Research Candidate**. It may be published as a prerelease only after the normal security and main-branch gates pass. The original full v2.0.0 research scope remains incomplete because native optimization/model training, independent blind human review, and final AWS billing evidence are not complete.

## Bounded research findings

### Gate E multi-agent pilot

The pooled V9–V11 live comparison covers six fresh static/synthetic travel tasks per arm. The arm totals below were recomputed from the saved records. Every arm had zero hard-constraint violations.

| Arm | Success | Model calls | Estimated cost | Mean latency |
|---|---:|---:|---:|---:|
| Direct | 4/6 | 6 | USD 0.003494 | 1.4918 s |
| Sequential | 6/6 | 18 | USD 0.004796 | 3.2247 s |
| Supervisor | 6/6 | 48 | USD 0.016469 | 6.9255 s |
| Parallel | 6/6 | 18 | USD 0.004877 | 2.1833 s |

Parallel matched the other multi-agent arms' success count in this sample with fewer calls and lower mean latency than Supervisor. The arms also differ in tools and solver access, so these results do not isolate agent count or establish a universal ranking. See the V9, V10, and V11 result JSON files in `research/results/v1.1.0/`.

### Memory and Reflection

On the single V10 no-cue memory task, structured recall, Hybrid relevant retrieval, and Hybrid structured compression retrieved the relevant item; lexical and embedding-only recall did not. Hybrid Full History retrieved the item but produced a failed task result, while structured compression succeeded. Recall and task success are separate measures; this one task is not a causal or general retrieval ranking.

The natural-error Reflection study completed eight fresh tasks. All eight initial candidates passed validation, with zero natural errors and zero revisions. **Natural-error repair rate is not estimable.** Historical seeded-error repairs remain separate evidence and were not relabeled as natural repairs.

### DSPy/GEPA and CPU policy learning

The corrected-label DSPy/GEPA pilot used 122 requests across its recorded runs. The b1 labels are invalid for an efficacy claim. In b2, the frozen 26-example validation metric was 0.9201 for both baseline and candidate, and the selected prompt was unchanged. This is a bounded prompt-optimization pilot with no measured gain, no held-out generalization evidence, and no weight update.

CPU LinUCB V3 trained for 180 episodes, made 180 policy updates over 48 parameters, then evaluated on 80 fresh simulator seeds. Frozen LinUCB scored mean reward 0.749319, success 96.25%, and hard-violation rate 3.75%, versus fixed Hybrid 0.701261 / 92.50% / 7.50% and fixed deterministic 0.096875 / 56.25% / 43.75%. LinUCB's mean resource cost was 1.405 simulator units, above Hybrid's 0.86 and deterministic's 0. It was a synthetic CPU policy study: zero model calls, no LLM weight training, and no promotion to the online default.

The separate experience-guided study did not improve results: mean reward was 0.699111 versus 0.728536 for no-experience routing and 0.752580 for frozen V3 LinUCB. Guidance changed 76 of 80 actions and had lower success/reward than those comparisons. The two studies are reported separately.

### Agent Lightning, route/weather, and prospective evaluation

Agent Lightning 1.0.3 completed one native local-controller live rollout: one DeepSeek call, three tool events, fourteen native events, one persisted reward, and clean controller shutdown. Estimated token cost was USD 0.000852. `is_train=false` and `training_eligible=false`; no optimizer step or model-weight update occurred. The official training path inspected for this campaign uses the VERL/vLLM GPU stack; the quick start uses one A100 and notes that its local runner is not supported on native Windows. No GPU/cloud training environment was authorized or started. See the [official installation guide](https://github.com/microsoft/agent-lightning/blob/main/docs/00-installation.md) and [quick start](https://github.com/microsoft/agent-lightning/blob/main/docs/01-quick-start.md).

The saved OSRM route matrix changed the Queenstown–Milford Sound example from an 81-minute simulated estimate to a 231-minute routed estimate, exceeding its 120-minute cap and changing feasibility. The saved Open-Meteo city-day observation changed a Rotorua-to-Taupō plan to Rotorua-to-Auckland; two revisions were persisted. These are bounded historical observations, not current traffic, a warning service, or end-to-end travel verification. Current route-provenance and same-city geometry regressions are covered by `test_live_planning_observations.py`.

The deterministic prospective challenge completed 24/24 with zero model calls. The final frozen-candidate live prospective study then ran six newly registered tasks, each with one shared DeepSeek proposal scored by Direct and candidate-constrained Hybrid. Both arms succeeded on 6/6, had zero hard violations, and correctly identified all 3 infeasible tasks. The study used 6 calls, 8,122 input and 1,106 output tokens, and USD 0.003766 estimated usage; mean elapsed time was 1,776.5 ms. All shared proposals retained route geometry, live price, and live availability as unknown. The Hybrid evaluator lacks an independent typed unknown-preservation score for infeasible outputs, so its zero/absence is not interpreted as those fields being dropped. This remains a small, single-model, fixed-evidence pilot.

Final result SHA-256: `eac9a8f3d71dcfdb85462195dcad56a3014c4d4d85c5f8630d830c5b7aff7615`. The protocol, tasks, answer key, amendments, original partials, and final result are indexed in `EXPERIMENT_INDEX.json`.

## Engineering, security, and publication status

- The manifest now enumerates Git-index tracked evidence in the v1.1.0 research tree, the final-freeze tree, and the textbook tree. Cache and temporary paths are excluded. The regression tests cover cache/untracked stability, change detection, missing tracked files, scope containment, and CRLF/Git-blob relationships.
- Two entries in the historical SHA256 list remain unverified against local path history: `DEEPSEEK_MODEL_USAGE_LEDGER.json` and the v1.1.0 research `README.md`. Their recorded hashes were not found in 23 and 29 local path-history commits respectively. They remain explicit mismatches; current hashes are not presented as historical replacements. The unified manifest records the Git blob IDs and current-version relation wherever verifiable.
- The GitGuardian finding comes from a synthetic redaction test case in historical commit `ec8b080a3efdfd59dcc131d5a304a037d6693d49`, path `backend/tests/test_gate_e_protocols.py`. Source context shows it is passed to exception-evidence redaction and asserted absent from sanitized output; it was not used as a provider credential. The current tests now construct a clearly synthetic placeholder. The historical commit is preserved, the dashboard was not authenticated, and the finding is **not marked resolved or false positive**.
- The final source was tested in the independent clean checkout at `8b657a8ad8488fd61e427bc10c89c94ade448ed1`. After PostgreSQL migrations, the locked backend suite passed **321 tests, 0 skipped**. The same checkout passed frontend lint, 76/76 frontend tests, and production build. The local Chromium product journey passed; after restarting the API, the trip, run, infeasible result, and four evaluation records remained persisted. The isolated Compose candidate was healthy and its local-only backend/frontend images passed container scanning in PR CI. These are candidate-branch results, not main-branch validation.
- The final manifest passed in the independent clean checkout: 240 tracked evidence assets and no missing local links. Its digest is kept in the companion checksum file to avoid making the indexed report self-referential. It covers 165 v1.1.0 research assets, 19 final-freeze assets, and 47 textbook assets. Fifty-two of 54 legacy entries have a verified historical path commit/blob; the two documented historical mismatches remain unverified. Same-city zero-distance handling and mixed live/simulated route-provenance reporting have regression coverage and passed with the backend suite.
- The final locally built textbook is a 27-page A4 PDF with all 20 chapter diagrams loaded. Every page was rendered and visually reviewed. Its SHA-256 is `0eac78103b03d9ab527e8b269550539ddf7dcd3095d38b39ed9ce65f4b90d49d`. This is a local artifact, not a public GitHub download.
- The completed candidate GitHub Actions run on source `8b657a8ad8488fd61e427bc10c89c94ade448ed1` is [run 48020638131](https://github.com/miku-wwl/voyage-mind/actions/runs/48020638131): full-history Secret scan and the backend/frontend/PostgreSQL/Chromium/container workflow passed. GitGuardian failed on the same head. The PR remains open and unmerged; main is still `77bc958b34ab2f7d46343c7923b7137c2292b783`, and no main CI run for this candidate exists. Branch protection reports no protected-branch configuration; this does not override the failed required security check or authorize bypass.
- Docker Hub CLI remains unauthenticated. A local-only Compose build and browser flow passed, but no candidate image was pushed, no registry digest exists, and the published Compose release file still pins the existing v1.0.0 images. No GitHub Release assets were uploaded. Local output artifacts are not described as public downloads.

## Cost reconciliation

The campaign ledger reconciles 549 prior DeepSeek API calls and USD 0.315170 estimated usage, plus the final six-call pilot at USD 0.003766, for **555 requests and USD 0.318936 estimated cumulative usage**. Cumulative input/output usage is 721,110 / 85,291 tokens. Reserved and unknown DeepSeek costs are zero; the USD 1.00 authorized estimate ceiling leaves USD 0.681064 estimated headroom. These are token-price estimates, not a provider invoice; the balance amount was neither saved nor disclosed, and no top-up or account setting was changed. Six new requests are request counts, not six additional independent tasks beyond the six-task evaluation itself.

AWS remains at the historical conservative estimate of USD 0.051583, including USD 0.011583 of unknown usage. Final billing is pending, no new Bedrock inference was made, the USD 1 reserve was untouched, and no persistent cloud resource was created.

## Project decision

The bounded research phase is **GO** with its limitations preserved. Product/engineering integration remains **PARTIAL_GO** until GitGuardian review, a normal PR merge, and exact main CI pass. The final research ZIP and textbook PDF are built and locally verified; public archive/textbook publication remains **PARTIAL_GO** because no authorized GitHub Release exists for download verification. Registry distribution is **PARTIAL_GO**. Advanced model training has not been executed because no compatible authorized training environment was provided; independent human review and final AWS billing remain external. The source candidate is frozen at PR #13 pending those gates. The original full v2.0.0 research scope remains **PARTIAL_GO**.

See `FINAL_ACCEPTANCE.json`, `COST_RECONCILIATION.json`, `FINAL_IMPLEMENTATION_MATRIX.json`, `RESEARCH_LIMITATIONS.md`, `REPRODUCIBILITY.md`, `CONTAINER_PUBLICATION.json`, and `OWNER_ACTIONS.md` for the detailed status and remaining external actions.
