# Current product and release

VoyageMind is a local, research-oriented travel-planning product. The stable product line is v2.2.x; the v2.2.0 release remains immutable and available as the rollback baseline. The latest patch release is published in the [GitHub Releases page](https://github.com/miku-wwl/voyage-mind/releases/latest).

## Product status

- Product engineering: GO.
- Durable run and evaluation recovery: accepted for the published v2.2 line.
- Offline fixture mode: zero paid model calls by default.
- Product mode is the default; the separate Research mode retains linked evaluation, learning, and research tools.
- Research scope: bounded studies are published with their negative and inconclusive findings.
- Original full research scope: PARTIAL_GO. Native Agent Lightning optimization, GPU-scale LLM weight updates, and independent human blind review were not completed.

This distinction matters: a stable product release does not imply that every advanced research objective was completed.

## Start and operate

Use [Deployment](DEPLOYMENT.md) for source-built or digest-pinned Compose setup. Use [Operations](OPERATIONS.md) for health checks, run recovery, and database backups. See [Architecture](ARCHITECTURE.md) to trace the persisted execution lifecycle.

## Research, learning, and history

- [Current research conclusions](RESEARCH.md)
- [中文源码学习路线](LEARNING_CN.md)
- [Immutable historical sources and recovery](ARCHIVE.md)
- [All stable and learning releases](https://github.com/miku-wwl/voyage-mind/releases)

The v2.2.0 tag remains the exact complete pre-purification source snapshot. No historical tag, release, evidence result, or checksum record is replaced by the current maintenance tree.
