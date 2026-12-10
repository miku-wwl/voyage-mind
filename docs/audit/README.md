# Independent engineering audit

The audit started from main `ee6a031c7ecec37e52d936967a7251901625780a`. It reviewed source and frozen evidence, ran the product against an isolated PostgreSQL instance, verified release bytes, and restored Git references into separate repositories.

## Source fixes and evidence

- Trip edits and replans lock the current revision while creating the next revision and run. A stale worker preserves the current trip state. The terminal event uses the persisted run state.
- The trace endpoint keeps its existing 100-span view and the exporter retains at most 100 spans.
- The obsolete evaluation component and unused frontend modules have recovery entries. The active evaluation route remains in [evaluation-page.tsx](../../frontend/src/features/voyage/evaluation-page.tsx).
- The v2.0.1 patch reuses an in-flight run for duplicate Plan requests on a revision, reads status before querying stream events, and finalizes a run when observation setup fails. The PostgreSQL regression suite exercises each case.
- The trip page refreshes the itinerary, revision history and run detail on a terminal event. The v2.1 runtime reconciles expired execution leases and preserves interrupted runs and provider holds. A retry of interrupted planning is an explicit **Plan trip** action on the current revision. See the [execution lifecycle](../ARCHITECTURE.md).
- [Research integrity corrections](RESEARCH_CORRECTIONS.md) cover TinyLM evaluation, the training index, and memory reporting.

Use [the development guide](../DEVELOPMENT.md) for the maintained checkout and [the release index](../FINAL_DELIVERY.md) for the stable product images. [Main CI](https://github.com/miku-wwl/voyage-mind/actions/workflows/ci.yml?query=branch%3Amain) lists the checks for each main commit.

## Restore archived files

[ARCHIVED_ASSETS.csv](ARCHIVED_ASSETS.csv) records each path, source hash, archive member hash and recovery command. The original screenshots are in the public [v2.0.0 research archive](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_Final_Research_Evidence.zip). The same path and exact bytes are available from the `v2.0.0` Git tag. For template source saved with Windows line endings in the ZIP, use the tag when the exact Git blob is required.

```powershell
git fetch origin tag v2.0.0
git show v2.0.0:research/results/v1.1.0/closure-2026-12-08/RESEARCH_INDEX.md
python docs/learning/verify_product_manifest.py
python docs/learning/build_learning_asset_manifest.py --check
python docs/advanced-agent-learning/run_experiments.py --check-index
```

The frozen product manifest covers 269 original assets. The verifier checks the current tree and the allowlisted release commit. The archive tool can also validate the public ZIP against its pinned SHA-256. The original checksum review verified 52 of 54 references. A later recovery verified the ledger's original CRLF bytes from Git blob `0307d3b9d30121da27925f2bb2a196984dc0552b` at commit `bebcd3e65d900a8101319a74f7db24611e61f986`. Current historical verification is 53 of 54. The original bytes referenced for `research/results/v1.1.0/README.md` remain unavailable.

`backend/scripts/build_research_evidence_manifest.py --check` is the historical generation check. Run it at the revision associated with its original inventory. For the maintained tree, use the three commands above. The fixed revision verifier accounts for archived paths and the learning verifier uses canonical Git blob bytes.

## Scope

Fixture and local application tests use a zero model budget. Historical live and offline conclusions remain in the [research index](../research/RESEARCH_INDEX.md). Agent Lightning native optimization, pretrained model fine tuning, LoRA, GPU training and independent human blind review remain unexecuted. Historical AWS billing is pending.
