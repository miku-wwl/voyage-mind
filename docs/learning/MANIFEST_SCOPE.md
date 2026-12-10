# Historical evidence recovery

The 269-item Product Manifest and its SHA-256 sidecar are fixed at the original v2.0.0 release. The maintained verifier checks retained files and the allowlisted archived files against their original Git object IDs and SHA-256. The frozen historical checksum review verified 52 of 54 references. A later recovery verified the ledger's original CRLF bytes, bringing the current total to 53 of 54. The historical README reference remains unmatched. [Recovery provenance](../audit/README.md)

Verify the two manifests from a full checkout.

```sh
python docs/learning/verify_product_manifest.py
python docs/learning/build_learning_asset_manifest.py --check
```

A full Git checkout includes the pinned v2.0.0 commit and supports offline verification. A shallow checkout can fetch that tag, or use the public ZIP for archive-only recovery. The current CI uses pinned Git objects.

## Recover a study or a file

```sh
python docs/learning/research_archive.py list --phase v1.1.0
python docs/learning/research_archive.py restore --file research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V3.json
python docs/learning/research_archive.py verify --from-zip work/VoyageMind_Final_Research_Evidence.zip --download
```

`restore` defaults to the ignored `work/recovered-evidence` folder. Set `--output` to a separate folder to use an independent workspace. Restore refuses existing files. With `--from-zip` it verifies the exact ZIP SHA-256 and each member before writing. For archived text with Windows line endings, the index records both the original ZIP member hash and the canonical Git blob hash.

The [archive map](../audit/ARCHIVED_ASSETS.csv) also identifies historical one-time runner scripts and old UI assets. To follow an original research procedure with its dependencies intact, use a separate checkout of the [pinned v2.0.0 source commit](https://github.com/miku-wwl/voyage-mind/tree/78c1bb2f0093e4fb74411adb1cee2bfa43552d10). The maintained checkout includes the current zero-cost replay and learning paths. The V3 and experience-guided result files can be retrieved alongside their still-tracked checkpoint and protocol. The historical release predates repository-level immutable release enforcement. Recovery checks the ZIP against the recorded SHA-256 and checks recovered files against their Git blob IDs.

The historical generator `backend/scripts/build_research_evidence_manifest.py --check` depends on the set of Git refs visible when it runs. The maintained verifier uses stable asset paths and checksums.
