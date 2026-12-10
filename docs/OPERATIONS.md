# Operate VoyageMind locally

Use Python, uv, pnpm, Docker Compose, and Git from the maintained [development setup](DEVELOPMENT.md). The default stack uses fixture planning and a loopback-only frontend. It keeps trips and checkpoints in PostgreSQL.

```sh
python tools/voyagemind.py up
docker compose ps
curl -fsS http://127.0.0.1:4173/api/live
curl -fsS http://127.0.0.1:4173/api/ready
curl -fsS http://127.0.0.1:4173/api/observability/runtime
```

Use the frontend port reported by Compose if the deployment overrides 4173. `/api/live` checks that the HTTP server responds. `/api/health` retains the PostgreSQL probe used by older clients. `/api/ready` requires an initialized checkpoint store and a responsive dispatcher. Its 503 response during startup, drain, or database interruption helps explain why a process that answers HTTP may be unable to claim work. The provider configuration in the execution metrics comes from local settings and incurs no network request.

## Inspect a run

Open **Agent activity** to see queue depth, the age of the oldest queued plan, occupied slots, and held model attempts. Slot capacity is local to the API instance. Database metrics describe surviving managed rows and recorded model attempts. Timeout and recovery counts describe those rows' persisted outcomes. Queue and execution means use claim timestamps available for the current schema. Provider connectivity is unprobed.

| Observation | Next action |
| --- | --- |
| `queued`, dispatcher ready, all planning slots occupied | Compare queue age with the configured deadlines. New work waits for a planning slot. The evaluation slot is separate. |
| `running` with few recent events | Inspect its claim deadline and the activity view. Search, tool and provider calls can be quiet while they are still working. |
| `failed`, recovery state `timed_out` or `interrupted` | The specific execution ended. The saved trip and any validated itinerary are still available. Start a new run after fixing the underlying issue. |
| `cancelled` with **Resume** available | Resume explicitly from the persisted checkpoint on the same trip revision. Forced cancellations require a new run. |
| Recovery required and a held cost | Match the local attempt and provider identifiers with usage evidence before trying paid execution again. The conservative hold remains until reconciled. |
| Readiness stays degraded | Inspect the PostgreSQL service and recent backend logs. Once PostgreSQL accepts requests again, monitor readiness and recovery events before submitting again. |

```sh
docker compose logs --since=10m backend postgres
```

Per-operation watchdog limits are configured with `VOYAGEMIND_TOOL_DEADLINE_SECONDS`, `VOYAGEMIND_TIMEOUT_SECONDS` (model transport), and `VOYAGEMIND_AGENT_STEP_DEADLINE_SECONDS`. Planning and evaluation claims have separate whole-job limits. In a single API process, at most two planning jobs and one evaluation can execute. On normal shutdown the dispatcher stops claiming, drains for `VOYAGEMIND_WORKER_DRAIN_SECONDS`, and terminates remaining isolated workers. Unexpected supervisor exits leave PostgreSQL to expire and reconcile the leases. A claimed job that never started can get one more claim. Started work that loses ownership ends with a persisted recovery status.

Known provider responses and their usage may settle an existing reservation after a run ends. A late response can release an unknown hold only when its immutable evidence matches the attempt, provider identifier and exact token counts. A timeout can occur after the provider received the request. Inspect attempt IDs, reservation status and response evidence before initiating another paid operation. Shared read-only travel-provider quotas use PostgreSQL across application processes.

## Backup, upgrade, rollback

1. Identify the project and database volume with `docker compose ls` and `docker compose ps`. Use the matching digest-pinned release files for the installed version.
2. Drain the backend before the backup. Wait for active work to finish or reach a terminal recovery state. Export the database with the configured database user. In Windows PowerShell use an output file inside the container and copy it out to keep the custom format binary intact.

   ```sh
   docker compose exec -T postgres pg_dump -U voyagemind -Fc -f /tmp/voyagemind-backup.dump voyagemind
   docker compose cp postgres:/tmp/voyagemind-backup.dump ./voyagemind-backup.dump
   ```

3. Use `pg_restore --list` and a restore into a separate test project to verify the backup. Apply the migration with the new backend image. Compare trip and revision counts, read an existing itinerary, and run the fixture journey before switching.
4. Roll back with the original digest-pinned deployment and its pre-upgrade database or a verified restore. Rows written after the upgrade require a deliberate forward-data export before rollback. The v2.2 schema downgrade refuses active managed runs, drops only the new timing fields and shared pacing data, and requires the dispatcher to be stopped.

Use a dedicated machine user for optional research. Keep provider keys in the configured environment, bind the service to loopback, use a local database account, and keep generated backups, logs, and research caches out of Git. Model configuration and the isolated DSPy procedure are in [Development](DEVELOPMENT.md).

The API accepts JSON mutations up to 1,000,000 bytes. A request above that limit receives HTTP 413.
