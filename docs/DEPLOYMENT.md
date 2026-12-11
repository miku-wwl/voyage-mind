# Deployment

## Build from source

For a local, fixture-only deployment:

    docker compose up --build --wait

Open http://127.0.0.1:4173. The frontend is bound to loopback. The default model budget is zero and the default planner uses the fixture model. PostgreSQL data is stored in the named voyagemind_postgres_data volume.

## Use published images

Download the Compose file from the [latest stable release](https://github.com/miku-wwl/voyage-mind/releases/latest/download/compose.release.yml). The file pins the backend, frontend, and PostgreSQL images by registry digest.

Create a private PostgreSQL password file beside the Compose file.

PowerShell:

    New-Item -ItemType Directory -Force secrets
    [IO.File]::WriteAllText((Join-Path (Get-Location) 'secrets/postgres_password.txt'), [guid]::NewGuid().ToString('N'), [Text.UTF8Encoding]::new($false))
    docker compose -f compose.release.yml up -d --wait

On Unix, create the same file under secrets/postgres_password.txt and restrict it to its owner with chmod 600. Do not commit the secrets directory.

The default published deployment uses fixture planning and a zero model budget. To enable a live provider, configure its key outside the image and deliberately set both run and batch budgets. Provider estimates are based on reported token usage and are not provider invoices.

## Stop and upgrade

Stop the stack without deleting its database:

    docker compose -f compose.release.yml down

Do not add the volume-removal flag unless you intentionally want to erase this deployment's database.

Before an upgrade, follow [Operations](OPERATIONS.md): stop new work, wait for active runs to finish or reach a terminal recovery state, create and verify a logical backup, then migrate and exercise a fixture trip against the new images. Keep the previous digest-pinned Compose file and a verified pre-upgrade database backup for rollback.

The v2.2.0 release remains an immutable rollback baseline. Current release source and image digests are recorded in each GitHub Release.
