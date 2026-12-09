# VoyageMind Final Delivery — Stable Product and Research Index

This is the current navigation page for the published product. It supersedes status summaries as an entry point; it does not replace or rewrite historical evidence.

## Frozen product release

| Item | Verified value |
|---|---|
| Stable release | [v2.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0) |
| Release source / main / tag commit | 78c1bb2f0093e4fb74411adb1cee2bfa43552d10 |
| Source tree | bdb6faa562a477dbea8e866b4e050d8cae5c6274 |
| Exact main CI | [48167811907](https://github.com/miku-wwl/voyage-mind/actions/runs/48167811907) — success on the release source |
| Pull requests | #13 and #14 merged |
| Required security checks | Passed on the merged candidate. GitGuardian check is green; finding 33046154 was dispositioned through its test-credential workflow. Provider validity remains unknown and is not claimed to be invalid. |
| Public Release assets | 17; independently downloaded and SHA-256 checked on 2026-12-09 |
| Research evidence manifest | 269 assets; remote paths present. Two legacy byte-level references remain historically unrecovered (52/54 verified). |

The table above records the original v2.0.0 research and product publication. For the maintained v2.0.1 source, see the [change log](../CHANGELOG.md) and [engineering audit](audit/README.md). The [latest product release](https://github.com/miku-wwl/voyage-mind/releases/latest) provides the published source tag, registry digests, and acceptance evidence.

## Start here

- [Download the latest published product and its acceptance evidence](https://github.com/miku-wwl/voyage-mind/releases/latest)
- [Chinese 20-chapter engineering overview PDF](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_AI_Agent_Engineering_CN.pdf)
- [Complete research evidence ZIP](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_Final_Research_Evidence.zip)
- [ZIP SHA-256 file](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_Final_Research_Evidence.zip.sha256)
- [Final acceptance](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/FINAL_ACCEPTANCE.json)
- [Final research report](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/FINAL_RESEARCH_REPORT.md)
- [Published v2.0.0 digest-pinned Compose](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/compose.release.yml)
- [Masterclass and source atlas](ai-agent-engineering-masterclass/README.md)
- [24-chapter Masterclass PDF](https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_CN.pdf)
- [Complete learning archive](https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_Archive.zip)
- [Learning archive SHA-256](https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_Archive.zip.sha256)

- [Advanced Learning release and CPU labs](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0)
- [Independent audit and evidence recovery](audit/README.md)

## Product deployment files have different version scopes

1. **Current source deployment** builds the checked-out source with [docker-compose.yml](../docker-compose.yml). Follow the root [README](../README.md) and [development guide](DEVELOPMENT.md).
2. **Current registry deployment** uses the [Compose attachment on the latest product release](https://github.com/miku-wwl/voyage-mind/releases/latest/download/compose.release.yml) and a release-specific PostgreSQL volume.
3. **Historical v2.0.0 deployment** uses the [Compose attachment on the v2.0.0 release](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/compose.release.yml) with these two historical image digests.
   - Backend: docker.io/minglai/voyagemind-backend@sha256:b82935648fa8742e1b9ac643fac0bce3d5cd6bffdd3bf2855abe4fe92e0f51d0
   - Frontend: docker.io/minglai/voyagemind-frontend@sha256:eac2c3675f769b60a96a01ced50108b7a929588540f3b525121a6683341a0be1
4. **Historical v1.0.0 compatibility example** is maintained in [compose.v1.0.0.compat.yml](../compose.v1.0.0.compat.yml). Older tutorials use the filename from the original source tag.

Fresh public registry manifest inspection on 2026-12-09 confirmed both digests and their Linux amd64 image children. The independently published Release Compose and prior digest-pinned deployment evidence provide the deployment contract; this document does not imply a new image build.

## Research scope and honest results

The stable product and bounded research program are complete within their stated scope. Research results include positive, negative, and non-estimable outcomes:

- The six-task live prospective comparison recorded Direct 6/6 and candidate-constrained Hybrid 6/6, zero hard-constraint violations, three infeasible cases and one insufficient-data case. These were paired strategy evaluations of the same six model proposals, not twelve independent model calls.
- The bounded six-task multi-agent pilot observed Sequential, Supervisor, and Parallel at 6/6, while Direct was 4/6. Supervisor used more calls and cost; the small sample and unequal tool/solver capabilities prevent a universal ranking.
- The DSPy pilot made 122 model requests; its valid second stage selected an unchanged prompt, with baseline and candidate score both 0.9201. No optimization gain or independent generalization was measured.
- Eight natural-error reflection tasks began successful; no natural error triggered a revision. The natural-error repair rate is therefore not estimable. Seeded-error repair evidence is separate.
- CPU LinUCB improved the measured synthetic V3 score relative to the fixed hybrid policy, at higher resource cost; this is not live-LLM policy generalization. Experience-guided execution regressed relative to its no-experience comparator in that pilot.
- A native Agent Lightning rollout was captured, but it produced no training-eligible trajectory, optimizer steps, or model-weight updates. GPU-level LLM training and independent human blind review were not executed.

See the [research index](research/RESEARCH_INDEX.md), frozen v2.0.0 acceptance artifacts, and [research limitations](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/RESEARCH_LIMITATIONS.md) for protocols and evidence.

## Historical snapshot handling

Files under research/results/final-freeze-2026-12-08/ are immutable pre-publication snapshots. Their values such as PR open, registry not published, or v2.0.0 not released describe the point when those documents were produced. They are not statements about the later v2.0.0 release. Preserve those files for provenance; use this index and the actual GitHub Release for present publication state.

The release research manifest records 269 assets. Its two unrecovered historical byte-hash references remain disclosed; the current versions and the rest of the manifest were verified. No historical hash was replaced to force a pass.

## Follow-up research and accounting

- Native Agent Lightning optimization, GPU-level LLM weight training, and independent human blind review are separate future research, not completed product capabilities.
- AWS historical billing reconciliation remains pending. No new Bedrock inference or AWS resource is authorized by this release.
- The historical DeepSeek ledger records 555 requests and an estimated USD 0.318936; this is a token-price estimate, not a provider invoice. No new model calls were made for the v2.0.0 publication.

The repository remains research-oriented travel planning software, not a live inventory or booking platform.
