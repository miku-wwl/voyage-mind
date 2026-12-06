# VoyageMind v0.1.1

**Autonomous Travel Planning Agent — research-ready product foundation**

VoyageMind is a local-first travel planning research application. A LangGraph agent selects registered tools, gathers bounded reference and synthetic data, and hands a candidate destination set to an OR-Tools CP-SAT planner. An independent validator checks the resulting itinerary before it is saved as a PostgreSQL trip revision.

## What this version does

- Create, search, revise, archive, and delete trips; persist trips, preferences, saved places, agent events, tool calls, and evaluations in PostgreSQL.
- Stream persisted agent events over Server-Sent Events and checkpoint graph state with LangGraph's PostgreSQL saver.
- Enforce the modeled date, budget, daily driving, must-visit, and excluded-place constraints, then independently validate a candidate plan.
- Run a deterministic fixture agent and a separate OR-Tools baseline against a versioned 30-scenario New Zealand dataset.
- View itinerary budgets, source references, limitations, and a MapLibre illustration from the saved backend result.

The frontend is an adapted migration of the real [satnaing/shadcn-admin](https://github.com/satnaing/shadcn-admin) source. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for commit provenance and license scope.

## Run locally with Docker Compose

Requirements: Docker Desktop with Compose, and enough free memory and disk for PostgreSQL and two application images.

```powershell
cd D:\workshop\dec\voyage-mind
docker compose up --build
```

Open <http://127.0.0.1:4173>. The default configuration uses the fixture model, synthetic travel estimates, and a USD 0 model budget. PostgreSQL data is kept in the named `voyagemind_postgres_data` volume. The backend applies Alembic migrations on startup.

To stop the application, use `docker compose down`. This leaves the database volume in place. Do not use `docker compose down -v` unless you intend to erase VoyageMind's local database.

## Run the published images

The v0.1.1 release Compose file runs the published backend and frontend images without local source, Python, or Node.js. It uses a separate named PostgreSQL volume and binds the UI to `127.0.0.1:4173`. Create a local secret file once, keep it for future restarts, then start the stack:

```powershell
New-Item -ItemType Directory -Force secrets | Out-Null
if (-not (Test-Path -LiteralPath 'secrets/postgres_password.txt')) {
  $dbPassword = [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
  [System.IO.File]::WriteAllText((Join-Path (Get-Location) 'secrets/postgres_password.txt'), $dbPassword)
  Remove-Variable dbPassword
}
docker compose -f compose.release.yml up -d
```

The password file is ignored by Git and mounted read-only into PostgreSQL and the backend. The manifest pins the public v0.1.1 backend and frontend images to their verified OCI index digests. Fixture Model, simulated travel data, and USD 0 model caps remain the defaults. If another local VoyageMind stack already uses port 4173, set `$env:VOYAGEMIND_FRONTEND_PORT = '4174'` before starting this one. The external model API key and positive cost limits are optional backend-only settings. To stop the stack without erasing its PostgreSQL volume, run `docker compose -f compose.release.yml down`; do not add `-v` unless you intend to delete that database.

## Runtime and data limits

This is a research baseline, not a booking service. Coordinates are static Wikidata reference points. Route times, distances, accommodation, flight and activity amounts are deterministic synthetic estimates; the map draws an explicitly labeled straight-line illustration. It does not query road networks, venues, opening hours, weather, schedules, or live inventory. Max walking distance and free-text requirements are captured but not evaluated as hard constraints in this version; use the structured, modeled constraints shown above and inspect each plan's limitations.

The fixture agent is not an LLM quality result. It makes deterministic tool calls through a real LangGraph graph, while OR-Tools performs the optimization. The OpenAI-compatible adapter is present but has not been validated with a live provider. Live calls remain disabled by default: both `VOYAGEMIND_MAX_COST_USD` and `VOYAGEMIND_MAX_BATCH_COST_USD` must be positive, and a versioned input/output token price card must be configured. Before each request, VoyageMind reserves a conservative estimate against both per-run and shared-batch caps. It records provider token usage when returned, holds the reservation as unknown when usage cannot be confirmed, and reports estimated cost separately from confirmed billing. The SDK performs no hidden retries. Do not treat the local estimate as a provider invoice.

Docker Compose passes model configuration only to the backend. Start from `.env.example` for local fixture use. To enable an external provider, configure the backend environment deliberately, use an up-to-date provider rate card and unique batch ID, and set both positive caps. This repository's default remains Fixture Model, simulated travel data, and USD 0.

## Development and validation

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the pinned toolchain, setup, tests, and CI workflow. Design decisions and current boundaries are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md), and [docs/EVALUATION.md](docs/EVALUATION.md). Planned research increments are listed in [docs/RESEARCH_ROADMAP.md](docs/RESEARCH_ROADMAP.md).

## License

Repository-owned files are under Apache-2.0 unless a more specific license or third-party notice applies. The migrated frontend preserves the upstream MIT license at `frontend/LICENSE`. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
