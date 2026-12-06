# VoyageMind v1.0.0

**Autonomous Travel Planning Agent — research-ready product foundation**

VoyageMind is a local-first travel planning research application. A LangGraph agent selects registered tools, gathers bounded reference and synthetic data, and hands a candidate destination set to an OR-Tools CP-SAT planner. An independent validator checks the resulting itinerary before it is saved as a PostgreSQL trip revision.

## What this version does

- Create, search, revise, archive, and delete trips; persist trips, preferences, saved places, agent events, tool calls, and evaluations in PostgreSQL.
- Stream persisted agent events over Server-Sent Events and checkpoint graph state with LangGraph's PostgreSQL saver.
- Enforce the modeled date, budget, daily driving, must-visit, and excluded-place constraints, then independently validate a candidate plan.
- Run a deterministic fixture agent and a separate OR-Tools baseline against a versioned 30-scenario New Zealand dataset.
- View itinerary budgets, source references, limitations, and a MapLibre illustration from the saved backend result.
- Submit separate read-only geocoding, road-route, and weather lookups with source, license, freshness, cache, and attribution metadata.
- Discover local stdio MCP tools and run a loopback-only browser workflow against explicitly allowlisted local sites.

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

The v1.0.0 release Compose file runs the published backend and frontend images without local source, Python, or Node.js. It uses a separate named PostgreSQL volume and binds the UI to `127.0.0.1:4173`. Create a local secret file once, keep it for future restarts, then start the stack:

```powershell
New-Item -ItemType Directory -Force secrets | Out-Null
if (-not (Test-Path -LiteralPath 'secrets/postgres_password.txt')) {
  $dbPassword = [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
  [System.IO.File]::WriteAllText((Join-Path (Get-Location) 'secrets/postgres_password.txt'), $dbPassword)
  Remove-Variable dbPassword
}
docker compose -f compose.release.yml up -d
```

The password file is ignored by Git and mounted read-only into PostgreSQL and the backend. The manifest pins the public v1.0.0 backend (`sha256:f1345db943cdd1ae5dcdbfbc3587bb574c70ff3555fde9a950fec44529c50901`) and frontend (`sha256:c295c57cbffa3cc88531f9eade9ce459e2d38381a64d3e9e3c427ab1fc7ec54a`) images by their verified OCI manifest digests. Both images target `linux/amd64` and identify source revision `43c71711281d2bfcd38fb93eb9ca77c3cbf37938`. Fixture Model, simulated travel data, and USD 0 model caps remain the defaults. If another local VoyageMind stack already uses port 4173, set `$env:VOYAGEMIND_FRONTEND_PORT = '4174'` before starting this one. The external model API key and positive cost limits are optional backend-only settings. To stop the stack without erasing its PostgreSQL volume, run `docker compose -f compose.release.yml down`; do not add `-v` unless you intend to delete that database.

## Runtime and data limits

This is a research candidate, not a booking service. The itinerary planner still uses static Wikidata reference points and deterministic synthetic route, accommodation, flight, and activity estimates; its map draws an explicitly labeled straight-line illustration. The separate **Read-only Tools** page can submit selected public geocoding, routing, and weather requests, but those observations are not merged into itinerary estimates. Live places, flights, accommodation inventory, rental cars, schedules, and opening hours are not connected. Max walking distance and free-text requirements are captured but are not evaluated as hard constraints; inspect each plan's limitations.

The fixture agent is not an LLM quality result. It makes deterministic tool calls through a real LangGraph graph, while OR-Tools performs the optimization. The OpenAI-compatible adapter is present but has not been validated with a live provider. Live calls remain disabled by default: both `VOYAGEMIND_MAX_COST_USD` and `VOYAGEMIND_MAX_BATCH_COST_USD` must be positive, and a versioned input/output token price card must be configured. Before each request, VoyageMind reserves a conservative estimate against both per-run and shared-batch caps. It records provider token usage when returned, holds the reservation as unknown when usage cannot be confirmed, and reports estimated cost separately from confirmed billing. The SDK performs no hidden retries. Do not treat the local estimate as a provider invoice.

Docker Compose passes model configuration only to the backend. Start from `.env.example` for local fixture use. To enable an external provider, configure the backend environment deliberately, use an up-to-date provider rate card and unique batch ID, and set both positive caps. This repository's default remains Fixture Model, simulated travel data, and USD 0.

Travel data requests are disabled by default. Live public lookups require both `VOYAGEMIND_DATA_MODE=LIVE_READ_ONLY_DATA` and `VOYAGEMIND_LIVE_DATA_ENABLED=true`; they remain separate observations and are not persisted as trip data. The Nominatim public service has a strict one-request-per-second policy and must not receive personal or confidential locations. The OSRM demo is for light non-commercial use without an uptime guarantee. Open-Meteo's free endpoint is for non-commercial evaluation and prototyping; commercial use requires the appropriate license. Review each provider's current terms before changing how these tools are used. The browser tool is restricted to configured loopback HTTP origins, and the local MCP server uses stdio; neither is an unrestricted web agent or a booking interface.

## Development and validation

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the pinned toolchain, setup, tests, and CI workflow. Design decisions and current boundaries are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md), and [docs/EVALUATION.md](docs/EVALUATION.md). Planned research increments are listed in [docs/RESEARCH_ROADMAP.md](docs/RESEARCH_ROADMAP.md).

## License

Repository-owned files are under Apache-2.0 unless a more specific license or third-party notice applies. The migrated frontend preserves the upstream MIT license at `frontend/LICENSE`. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
