# Manifest Scope and Historical Snapshot Handling

The stable product manifest at `v2.0.0` remains the original 269-asset artifact. It is not regenerated or replaced by this learning extension. Its 54 legacy checksum references retain the original status counts, including the two historical mismatches.

The consolidated main verifies 248 retained product assets and 21 screenshot assets from the pinned v2.0.0 commit. The public ZIP and member evidence are recorded in the [archive map](../audit/ARCHIVED_ASSETS.csv). The product release manifest stays fixed.

## What the original fixed-tag checks showed

`backend/scripts/build_research_evidence_manifest.py --check` was run at the `v2.0.0`, `masterclass-v1.0.0`, and current-main checkouts. All three returned `Unified research evidence manifest is stale or incomplete.` A targeted comparison found:

- The v2.0.0 checkout has the same 269 asset paths and bytes as its manifest, but one frozen historical provenance count for `research/results/v1.1.0/DEEPSEEK_MODEL_USAGE_LEDGER.json` records 23 searched commits while the current local ref set exposes 14. The generator uses `git rev-list --all`, so the output changes with which branches/tags happen to exist. Re-running it would rewrite history-derived metadata.
- The immutable `masterclass-v1.0.0` tag adds exactly `manual/diagrams/21-reward-design.svg` and `manual/diagrams/22-end-to-end-product.svg` to a generator that scans all of `manual/`. Those two learning diagrams are not in the frozen 269-asset product manifest.
- Current main had the same two extra paths and the same ref-dependent historical count. The other 269 asset bytes and the 61 recorded local links matched; the stored manifest lists no broken local links.

The old generator and historical manifest are left untouched. The two learning-only diagrams now live under `docs/ai-agent-engineering-masterclass/diagrams/`. The original tag and its 51-page PDF/ZIP remain unchanged. A separate deterministic verifier checks the product manifest against an explicit Git revision without re-searching mutable refs; a separate learning manifest covers course and advanced-learning files under `docs/`.

## Reproduce

From each checkout, run the scoped verifier against that checkout's `HEAD`:

```powershell
python docs/learning/verify_product_manifest.py --revision HEAD
python docs/learning/build_learning_asset_manifest.py --check
```

To examine the pre-isolation historical Masterclass tag, the first command intentionally reports the two extra learning diagrams as scope leakage. It must not rewrite that tag or the 269-asset product manifest.
