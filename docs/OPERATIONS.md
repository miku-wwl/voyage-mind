# Operations

## Health and readiness

The default stack binds the frontend to loopback and stores application data in PostgreSQL.

    docker compose ps
    curl -fsS http://127.0.0.1:4173/api/live
    curl -fsS http://127.0.0.1:4173/api/ready
    curl -fsS http://127.0.0.1:4173/api/observability/runtime
    docker compose logs --since=10m backend postgres

Liveness reports whether the API process responds. Readiness also requires the checkpoint store and dispatcher to be usable. A 503 can occur while PostgreSQL is unavailable or the service is starting. Provider connectivity is not probed.

## Run recovery

The activity view reports persisted run states, queued work, occupied local worker slots, and model usage holds.

- A queued run waits for a free planning or evaluation slot.
- A run that reached its deadline is recorded as timed out or interrupted. Start a new run after diagnosing the cause.
- A cooperative cancellation can be explicitly resumed from its checkpoint. Forced termination requires a new run.
- A reservation with an unknown provider outcome remains held. Reconcile it against matching provider evidence before making another paid request.

The watchdog enforces operation and whole-run deadlines and reaps stalled child workers. PostgreSQL leases and attempt fencing prevent a late worker from overwriting newer state. A process restart does not automatically repeat an uncertain model request. See the [architecture](ARCHITECTURE.md) for transaction boundaries.

## Database backup and rollback

Before an upgrade, identify the Compose project and stop new work. Wait for managed runs to finish or reach a terminal recovery state, then export a custom-format backup:

    docker compose exec -T postgres pg_dump -U voyagemind -Fc -f /tmp/voyagemind-backup.dump voyagemind
    docker compose cp postgres:/tmp/voyagemind-backup.dump ./voyagemind-backup.dump
    pg_restore --list ./voyagemind-backup.dump

Restore the backup into an isolated PostgreSQL project and read existing Trip, Revision, Run, Evaluation, and ledger records before relying on it. For an upgrade, keep a verified pre-upgrade backup and the previous digest-pinned Compose file. Roll back with the matching old image digests and a compatible verified database; data written after upgrade may require a deliberate forward export.

Stopping Compose keeps the volume. Do not remove a database volume as routine cleanup. See [Deployment](DEPLOYMENT.md) for startup and upgrade steps.
