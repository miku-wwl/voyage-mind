# Product, deployment and evidence

The [latest stable release](https://github.com/miku-wwl/voyage-mind/releases/latest) records its source revision, scanned image digests and public attachment checksums. Keep its digest-pinned Compose file with the deployment backup.

| Need | Entry point |
|---|---|
| Run the checkout | [Source quick start](../README.md) |
| Deploy published images | [Latest release and digest-pinned Compose](https://github.com/miku-wwl/voyage-mind/releases/latest) |
| Understand execution and recovery | [Architecture](ARCHITECTURE.md) and [operations](OPERATIONS.md) |
| Follow the course | [Chinese learning atlas](LEARNING_SOURCE_ATLAS.md) |
| Verify old evidence | [Archive and manifest](learning/MANIFEST_SCOPE.md) |

## Install from images

In a dedicated deployment folder download `compose.release.yml` from the selected stable release. Create `secrets/postgres_password.txt` with a fresh database password and restrict local access to the file. Start with `docker compose -f compose.release.yml up -d --wait`. The workspace serves `http://127.0.0.1:4173` with the fixture model. Each release attachment identifies its PostgreSQL volume.

## Upgrade a populated v2.1.0 database

Use a logical copy into the new release database. This keeps the old Compose deployment usable for rollback and provides an independent check that the migration handles existing rows.

1. Quiesce the old application by stopping its backend and frontend. Leave its PostgreSQL service available to export a consistent database.
2. Export via PostgreSQL `pg_dump`. Keep the backup and checksum in a private location. The backup can contain user records and model usage evidence.
3. In a separate folder and Compose project, start only the new PostgreSQL service and restore the backup into its empty database with `pg_restore`.
4. Start the new backend and frontend. The backend applies Alembic migrations. Check a saved trip, its events and revision history, an existing memory, and an evaluation export before switching use to the new stack.
5. Use the v2.1.0 deployment and its original volume for rollback. Export records created after switching to v2.2.0 before restoring or switching back.

Schema rollback from `20261210_0009` to `20261210_0008` drops execution timing fields and the shared travel-provider pacing table. Stop the dispatcher and drain managed work before downgrading. The migration refuses downgrade when late settlements exist, because the older schema cannot represent those ledger entries. Preserve the current ledger and use the verified pre-upgrade copy for rollback.

## Fixed historical editions

- [v2.1.0](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.1.0) is the immutable rollback release for the new execution schema. [v2.0.1](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.1) preserves the earlier background-task implementation.
- [v2.0.0 product, Chinese textbook and research archive](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0) preserves the original product study and its 269-item manifest. [PDF](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_AI_Agent_Engineering_CN.pdf) · [Research ZIP](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_Final_Research_Evidence.zip) · [ZIP SHA-256](https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/VoyageMind_Final_Research_Evidence.zip.sha256)
- [Masterclass v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0) and [Advanced Learning v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0) pin the original courses. Use the [current source atlas](LEARNING_SOURCE_ATLAS.md) for code locations that moved.
- [v1.0.0 compatibility Compose](../compose.v1.0.0.compat.yml) deploys the original v1 images.

The original full research scope remains **PARTIAL_GO**. See [research limits and experiment results](research/RESEARCH_INDEX.md). AWS historical billing remains pending.
