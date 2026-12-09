# VoyageMind — Research-Oriented Travel Planning Agent

**Stable product release: v2.0.0 · Bounded agent-engineering research is complete; the original full research scope remains PARTIAL_GO.**

VoyageMind is an **Autonomous Constraint-aware Travel Planning and Agent Research Platform**. It combines a LangGraph agent runtime, provider and tool adapters, route/weather evidence, OR-Tools optimization, and an independent itinerary validator. This is an agent system with bounded tool use, persisted evidence, and constraint checks—not a thin LLM API wrapper. It is local-first and research-oriented; it does not book or sell travel.

## Current release and learning materials

The authoritative v2.0.0 delivery index is [docs/FINAL_DELIVERY.md](docs/FINAL_DELIVERY.md). It resolves historical pre-publication snapshots and distinguishes the source deployment, v2.0.0 digest-pinned Release Compose, and the retained v1.0.0 compatibility example.

The expanded [AI Agent Engineering Masterclass](docs/ai-agent-engineering-masterclass/README.md) is a separate educational release tied to the unchanged v2.0.0 source. It includes the source atlas, 16 zero-cost labs, an interview workbook, English portfolio presentations, and an advanced-training feasibility roadmap. Download the [24-chapter Chinese PDF](https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_CN.pdf) or the [complete learning archive](https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_Archive.zip). The independent [Advanced Agent Learning supplement](docs/advanced-agent-learning/README.md) adds from-scratch runtime and tool labs, CPU policy training, and a tiny causal language-model exercise; download it from the [advanced-learning-v1.0.0 release](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0).

The [independent audit](docs/audit/README.md) records the maintained source fixes, research corrections, and archive recovery map. The [research index](docs/research/RESEARCH_INDEX.md) links the frozen studies, and the [development guide](docs/DEVELOPMENT.md) covers source deployment.

## Product capabilities

- Create, search, revise, archive, and delete trips; persist trips, preferences, saved places, agent events, tool calls, and evaluations in PostgreSQL.
- Stream persisted agent events over Server-Sent Events and checkpoint graph state with LangGraph's PostgreSQL saver.
- Enforce the modeled date, budget, daily driving, must-visit, and excluded-place constraints, then independently validate a candidate plan.
- Run a deterministic fixture agent and a separate OR-Tools baseline against a versioned 30-scenario New Zealand dataset.
- Compare Direct, ReAct, Plan-and-Execute, Hybrid, Sequential, Supervisor, and Parallel agent strategies with persisted run, tool, evaluation, and budget records.
- Keep live model calls disabled by default; when explicitly enabled, reserve estimated cost against per-run, batch, and project campaign limits before a request.
- View itinerary budgets, source references, limitations, and a MapLibre illustration from the saved backend result.
- Submit read-only route and weather observations with source, license, freshness, cache, and attribution metadata. Eligible road-matrix observations can inform OR-Tools, and selected route geometry can be stored as advisory map evidence.
- Discover local stdio MCP tools and run a loopback-only browser workflow against explicitly allowlisted local sites.

The frontend is an adapted migration of the real [satnaing/shadcn-admin](https://github.com/satnaing/shadcn-admin) source. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for commit provenance and license scope.

## Research evidence

VoyageMind retains bounded, versioned experiments rather than making a general claim that one agent design is best. Across the six-task Gate E live comparison, Direct succeeded on 4/6 tasks (6 calls, USD 0.003494 estimated cost, 1.4918 s mean latency); Sequential on 6/6 (18 calls, USD 0.004796, 3.2247 s); Supervisor on 6/6 (48 calls, USD 0.016469, 6.9255 s); and Parallel on 6/6 (18 calls, USD 0.004877, 2.1833 s). All four arms had zero hard-constraint violations. The sample is too small to support a general ranking, and the arms differ in tools and solver access as well as agent count.

Other retained findings include a no-cue memory counterexample: structured recall, Hybrid relevant retrieval, and Hybrid structured compression succeeded, while lexical and embedding-only recall failed and Hybrid full history also failed. The Reflection natural-error pilot observed 0 natural errors among 8 first-pass successes, so repair rate is not estimable. DSPy/GEPA's corrected-label b2 run left the 26-example validation metric unchanged at 0.9201 and selected no prompt change. In a CPU-only synthetic simulator, frozen LinUCB reached 0.749319 mean reward and 96.25% task success, versus 0.701261/92.50% for fixed Hybrid and 0.096875/56.25% for fixed deterministic; its mean resource cost was higher (1.405 units versus 0.86 and 0). A separate experience-guided run scored 0.699111, below no-experience routing at 0.728536 and frozen LinUCB at 0.752580. An Agent Lightning 1.0.3 live rollout verified integration events and reward persistence, not optimization or model training.

The final frozen-candidate prospective live pilot adds six previously unexposed task records and pairs one shared DeepSeek proposal with Direct scoring and candidate-constrained OR-Tools scoring. Both arms succeeded on 6/6, had zero hard-constraint violations, and correctly identified all three infeasible requests. The six provider calls used an estimated USD 0.003766; the usage ledger reconciled with zero reserved and unknown cost. This is a small, single-model study on fixed saved route evidence. All six shared proposals listed route geometry, live price, and live availability as unknown; the Hybrid evaluator does not independently type-score those fields for infeasible outputs. The result does not establish population-level generalization or a universal strategy ranking.

One bounded OSRM/Open-Meteo study passed real route-matrix values into OR-Tools and saved selected-route geometry. The captured route snapshot is historical; it is not current travel advice, real-time traffic, or a navigation guarantee. Prices, lodging inventory, and booking availability remain unverified. The 24-task deterministic prospective proof is not live-model generalization or human review. The current final-freeze report is indexed at [research/results/final-freeze-2026-12-08/FINAL_RESEARCH_REPORT.md](research/results/final-freeze-2026-12-08/FINAL_RESEARCH_REPORT.md).

The campaign ledger records 555 DeepSeek API requests and an estimated USD 0.318936 cumulative usage; these are request counts, not 555 independent evaluated tasks, and the estimate is not a provider invoice. The final six-task live pilot contributed 6 requests and USD 0.003766 of that total. AWS historical unknown usage remains USD 0.011583 pending final billing evidence.

The stable product scope is v2.0.0. The original full research scope remains **PARTIAL_GO** because native Agent Lightning optimization, GPU-level LLM weight training, independent blind human review, and final AWS billing are not complete. The research report preserves the completed bounded results and limitations. The official release record is the source of truth for the merged source SHA, exact-main CI, security status, OCI image digests, and downloadable asset hashes; see the [GitHub Releases page](https://github.com/miku-wwl/voyage-mind/releases) for published versions and downloads.

## Textbook and research archive

The 20-chapter Chinese textbook and complete research archive are versioned with their release. The release assets include the PDF, research ZIP, SHA-256 sidecar, manifest, final reports, and digest-pinned Compose file. Check the [GitHub Releases page](https://github.com/miku-wwl/voyage-mind/releases) for published files; the release record identifies the exact source and verification results. To build the textbook from a checkout:

```powershell
uv run --project backend python manual/build_textbook.py --output "VoyageMind_AI_Agent_Engineering_CN.pdf"
```

## Run locally with Docker Compose

Requirements: Docker Desktop with Compose, and enough free memory and disk for PostgreSQL and two application images.

```powershell
git clone https://github.com/miku-wwl/voyage-mind.git
Set-Location voyage-mind
docker compose up --build
```

Open <http://127.0.0.1:4173>. The default configuration uses the fixture model, synthetic travel estimates, and a USD 0 model budget. PostgreSQL data is kept in the named `voyagemind_postgres_data` volume. The backend applies Alembic migrations on startup.

Quick learning path: create a trip in the browser, execute it with Fixture Model, inspect the proposed route and constraint results, review the persisted agent activity, then open the linked research results and manifest. The fixture workflow makes no paid model calls.

To stop the application, use `docker compose down`. This leaves the database volume in place. Do not use `docker compose down -v` unless you intend to erase VoyageMind's local database.

## Run the published images

The published images are [voyagemind-backend](https://hub.docker.com/r/minglai/voyagemind-backend) and [voyagemind-frontend](https://hub.docker.com/r/minglai/voyagemind-frontend). Download the digest-pinned Compose file from the v2.0.0 release for the exact registry digests. The checked-in `compose.release.yml` remains a v1.0.0 compatibility example; use the release attachment for current image digests. Run these commands from the repository root. The release stack defaults to Fixture Model, simulated travel estimates, zero model spend, loopback access, and its own persistent PostgreSQL volume.

```powershell
New-Item -ItemType Directory -Force secrets | Out-Null
if (-not (Test-Path -LiteralPath 'secrets/postgres_password.txt')) {
  $dbPassword = [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
  [System.IO.File]::WriteAllText((Join-Path (Get-Location) 'secrets/postgres_password.txt'), $dbPassword)
  Remove-Variable dbPassword
}
Invoke-WebRequest -Uri 'https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/compose.release.yml' -OutFile 'compose.v2.0.0.release.yml'
docker compose -f compose.v2.0.0.release.yml up -d
```

To stop the stack without erasing its database, run `docker compose -f compose.v2.0.0.release.yml down`; do not add `-v` unless you intend to delete that database.

## Runtime and data limits

VoyageMind is a research-oriented planning product, not a booking service. Fixture mode uses static reference points and deterministic synthetic route, accommodation, flight, and activity estimates; its map draws an explicitly labeled straight-line illustration. When the optional live observation path is enabled, a saved route matrix can enter the solver and selected road geometry can replace the illustration for an eligible, matching route. Such a result may mix live route evidence with simulated activities and stays. Route data exclude traffic, closures, access conditions, and navigation guarantees. Weather forecasts are estimates, not official warnings. Live places, flights, accommodation inventory, rental cars, schedules, and opening hours are not connected. Max walking distance and free-text requirements are captured but are not evaluated as hard constraints; inspect each plan's limitations.

The fixture agent is not an LLM quality result. It makes deterministic tool calls through a real LangGraph graph, while OR-Tools performs the optimization. The project has retained bounded live DeepSeek API studies; this does not make a model provider the default. Live calls remain disabled by default: both `VOYAGEMIND_MAX_COST_USD` and `VOYAGEMIND_MAX_BATCH_COST_USD` must be positive, and a versioned input/output token price card must be configured. Before each request, VoyageMind reserves a conservative estimate against per-run, shared-batch, and project-campaign caps. It records provider token usage when returned, holds the reservation as unknown when usage cannot be confirmed, and reports estimated cost separately from confirmed billing. The SDK performs no hidden retries. Do not treat the local estimate as a provider invoice.

Docker Compose passes model configuration only to the backend. Start from `.env.example` for local fixture use. To enable an external provider, configure the backend environment deliberately, use an up-to-date provider rate card and unique batch ID, and set both positive caps. This repository's default remains Fixture Model, simulated travel data, and USD 0.

Travel data requests are disabled by default. Live public lookups require both `VOYAGEMIND_DATA_MODE=LIVE_READ_ONLY_DATA` and `VOYAGEMIND_LIVE_DATA_ENABLED=true`; results carry per-observation source and freshness metadata. Do not send personal or confidential locations to public endpoints. The Nominatim public service has a strict one-request-per-second policy. The OSRM demo is for light non-commercial use without an uptime guarantee. Open-Meteo's free endpoint is for non-commercial evaluation and prototyping; commercial use requires the appropriate license. Review each provider's current terms before changing how these tools are used. The browser tool is restricted to configured loopback HTTP origins, and the local MCP server uses stdio; neither is an unrestricted web agent or a booking interface.

## Development and validation

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the pinned toolchain, setup, tests, and CI workflow. Design decisions and current boundaries are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md), and [docs/EVALUATION.md](docs/EVALUATION.md). Planned research increments are listed in [docs/RESEARCH_ROADMAP.md](docs/RESEARCH_ROADMAP.md).

## License

Repository-owned files are under Apache-2.0 unless a more specific license or third-party notice applies. The migrated frontend preserves the upstream MIT license at `frontend/LICENSE`. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
