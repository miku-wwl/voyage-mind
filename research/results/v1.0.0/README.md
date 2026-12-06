# v1.0.0 Research Results Archive

This directory preserves the core, sanitized result records for the VoyageMind v1.0.0 offline research baseline.

## Included

- `EXPERIMENT_RESULTS.csv` and `EXPERIMENT_RESULTS.json`: all 340 scenario rows and ten run summaries for `planning-research-v2` TRAIN and VALIDATION.
- `DATASET_MANIFEST.json`: source dataset versions, hashes, sizes, limitations, and held-out status.
- `raw/runs/`: ten original run-level JSON exports.
- `raw/validation-strategy-comparison.json`: the paired VALIDATION strategy comparison export.
- `raw/learning/`: synthetic experiences, frozen policies, and learning summary exports.
- `SHA256SUMS.txt`: hashes for every file in this directory except this checksum file.

## Provenance and interpretation

- Run source: `ff08b5e767871cded65a774e40c5b834b5d1326f`.
- Planning dataset: `planning-research-v2`, SHA-256 `af25349dcd4365e7d10f5f877f3afca7cd66a28c2a47cd0bede570f69c2a3d8d`.
- Reward version: `voyagemind-reward-v1`.
- Ten runs, 340 rows; each run contains 26 scorable rows and 8 `NOT_TESTED` rows.
- All planning strategy rows use synthetic/deterministic tools; model calls and billed model cost were 0.
- The two transport availability failures and all other failures are retained as recorded.

The historical result files are not modified by later research fixes. See [RESEARCH_RESULTS.md](../../../docs/research/RESEARCH_RESULTS.md) and [REPRODUCIBILITY.md](../../../docs/research/REPRODUCIBILITY.md).
