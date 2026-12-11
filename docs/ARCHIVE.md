# Historical archive and recovery

The maintained checkout contains product source, active tests, deployment files, and current operating guidance. Historical research data, experiment runners, textbooks, and process reports remain recoverable from immutable Git history and published releases.

## Fixed source

The complete pre-purification tree is immutable tag v2.2.0:

- Commit: 69c20a9ec6167f2f309b5da6a8e8035888205470
- Tree: 1df0a4178550abdca7d20c39add935bef0d07e5d
- Indexed archived files: 383
- Archived Git blob bytes: 9,367,421
- Inventory SHA-256: 2fd45c6d65cd11b65af659b22a9378646dce7330a75251c6a706ebe812b62e54

The compact [machine-readable index](ARCHIVE_INDEX.json) lists every archived scope, exception, count, and digest. The maintained verifier reads and hashes each Git object in those scopes.

## Verify and browse

From a full Git clone with tags fetched:

    git fetch --tags origin
    python tools/voyagemind.py archive verify
    python tools/voyagemind.py archive list --prefix research/

The archive check validates all indexed Git blobs, the v2.2.0 tag and tree identities, the original 269-asset Product Manifest and sidecar, the 57-entry Learning Manifest, 71 archived-asset mappings, and 54 legacy checksum entries. The historical checksum state remains 53/54; the original referenced README bytes were not recovered.

## Historical fee reconciliation

The one-time historical budget importer is maintained at `backend/maintenance/import_historical_usage.py`. It reads the four source ledgers and 31 referenced result artifacts directly from the fixed v2.2.0 Git commit (`69c20a9ec6167f2f309b5da6a8e8035888205470`), validates the original paths and SHA-256 values, and reconstructs CRLF checkout bytes only when they match the registered digest. It performs no archive extraction or file materialization. The authorized import manifest remains at `backend/maintenance/CUMULATIVE_USAGE_IMPORT_MANIFEST.json` with canonical SHA-256 `68230dbcda47dd737fadfce077637511d008c9315ec8bb5cde42adf2d22246d6`. All 35 source/result working copies were removed from the maintenance tree after matching the fixed v2.2.0 blob OIDs and authorized manifest hashes; the original Git objects remain recoverable and are not importer inputs. The old `backend/scripts/import_historical_usage.py` path remains as a compatibility shim.

From a full Git clone with the v2.2.0 tag available, run `python backend/maintenance/import_historical_usage.py` to verify the plan without database writes. The legacy command `python backend/scripts/import_historical_usage.py` forwards to the same entry point. Only the explicit `--apply` option writes a historical import to PostgreSQL.

The importer accepts the fixed authorized manifest for verification; manifest regeneration is retired. The former `--write-manifest` option is rejected by both entry points, and edits to the manifest fail its pinned SHA-256 check. A clone must contain the v2.2.0 tag and its Git objects; if they are missing, fetch them with `git fetch --tags origin` or use a full clone. The dry-run does not recreate the manifest or write database state.

The original frozen manifest is recoverable from the immutable source tree with `git show v2.2.0:research/results/v1.1.0/CUMULATIVE_USAGE_IMPORT_MANIFEST.json`; its SHA-256 matches the authorized current copy.

## Recover one file safely

The command refuses paths outside the indexed historical allowlist, refuses the current repository as a destination, verifies the exact Git object, and creates the destination exclusively. It never overwrites an existing file.

    python tools/voyagemind.py archive extract research/results/v1.1.0/README.md --output ../voyagemind-recovered/v1.1.0-README.md

That command recovers the v2.2.0 version of the path. It does not claim to reproduce the missing bytes referenced by the original historical checksum.

For an entire historical workspace, use a separate checkout:

    git worktree add --detach ../voyage-mind-v2.2.0 v2.2.0

Remove the worktree only after confirming that no session uses it.

## Published editions and evidence

- [v2.0.0 research evidence release](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0) includes the original research ZIP and checksum.
- [Masterclass v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0) preserves its published learning edition.
- [Advanced Learning v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0) preserves the standalone learning release.
- v2.1.0 and v2.2.0 Git tags retain their exact TinyLM supplement, model weights, research records, and original source tree.

A PDF is not a substitute for editable textbook sources or experiment code. Those remain available through their exact Git tags. Historical releases, tags, and model results are not rewritten by repository purification.
