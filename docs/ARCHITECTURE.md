# Architecture and decisions

VoyageMind is a single-process modular monolith: a React SPA, a FastAPI API/runtime, and PostgreSQL. Docker Compose is the local packaging boundary. The browser talks to `/api`; the production frontend server proxies those paths to the backend so the app uses one origin.

## Main request path

1. The frontend sends a validated `TripRequest` and structured constraints.
2. FastAPI persists the trip and revision, queues a planning run, and returns its identifiers.
3. The LangGraph graph selects registered read-only tools, records observations and events, and drafts candidate destinations.
4. OR-Tools CP-SAT builds a day-by-day itinerary subject to the constraints currently represented in its model.
5. A separate validation function checks dates, per-day driving, budget arithmetic, budget compliance, exclusions, and required places.
6. The API persists a successful itinerary to its trip revision. The frontend streams run events from PostgreSQL-backed SSE and reads the saved result.

## Technology decisions

- **Python and FastAPI:** use one typed backend language for the API, agent, solver, and evaluation runner.
- **LangGraph:** provide an explicit state graph, conditional paths, tool-call loop, graph-boundary cancellation, and checkpoint/resume without adding a second orchestration framework.
- **PostgreSQL:** persist business state, run/event history, evaluations, and LangGraph checkpoints in a durable local service. SQLAlchemy 2.x and Alembic own schema access and migrations.
- **Single agent first:** keep tool selection and evidence collection inspectable while research compares planning strategies; specialized agents are a later experiment.
- **LLM plus OR-Tools:** let a model select evidence-gathering tools and propose candidate cities, while the deterministic CP-SAT model owns the currently encoded numeric route/budget optimization and independent checks.
- **Fixture and live-provider separation:** fixture runs work offline and cost nothing; the OpenAI-compatible adapter can be selected separately but is blocked when the configured spend ceiling is zero.
- **Evaluation as a separate subsystem:** the 30-case versioned dataset runs against either a deterministic solver baseline or a LangGraph fixture strategy and stores scenario-level metrics.
- **Synthetic travel environment:** keep the product runnable without paid services. Coordinates are static reference data; estimated routes and prices are synthetic and labeled as such.

## PostgreSQL schema

Alembic migration `20261206_0001_initial` creates `trips`, `trip_revisions`, `saved_places`, `user_preferences`, `agent_runs`, `agent_events`, `tool_calls`, `evaluation_runs`, and `evaluation_results`. Flexible request, itinerary, event, preference, and metric payloads use PostgreSQL JSONB; key relationships use UUID foreign keys and revision uniqueness constraints. Startup runs `alembic upgrade head`; it does not drop and recreate tables.

Each run's LangGraph `thread_id` is its run UUID. Production graph invocations use `PostgresSaver`; fixture evaluation uses `MemorySaver` only to keep each short-lived benchmark scenario isolated. The business run row, user-facing event log, and graph checkpoint are separate records with different purposes.

## API and observability

The API is under `/api`: trips and revisions, run details/events/cancel/resume, places, preferences, settings, evaluations, and health. SSE event history is read from persisted `agent_events`, then streamed after the client's cursor. Request middleware adds a request ID and records short-lived OpenTelemetry spans in an in-memory exporter exposed at `/api/observability/traces`; those spans are lost on restart, while trip/run/evaluation data remain in PostgreSQL.

Runs execute as in-process FastAPI background tasks. Checkpoints and an explicit resume endpoint are present, but v0.1 has no durable job queue or automatic crash-recovery scheduler. The app is a local, single-user research workspace and has no account authentication.

## Modeled constraints and limits

OR-Tools uses integer minor currency units for estimates, one city choice per day, route transitions, nightly synthetic lodging, activity estimates, visit requirements, budget ceilings, and driving-time ceilings. Confirmed preferred destinations are soft rewards. The independent validator checks the corresponding saved itinerary instead of trusting solver status.

Only 11 New Zealand city/landmark reference points are available. A named destination is a hard first stop; a region such as South Island can provide a set of candidate city stops. Walking distance, venue-level activities, arbitrary free-text requirements, opening hours, accessibility, weather, and live transport data are not evaluated. If those constraints matter, do not treat a generated estimate as a complete plan.

## Security and cost boundary

The registered tools perform bounded reference lookup or deterministic simulation; none books or pays for travel. The default Compose config uses `FIXTURE_MODEL`, `SIMULATED_DATA`, and a USD 0 cost ceiling. API keys are secrets in backend environment configuration and are not returned by the settings API. CORS is restricted to configured origins, and the production UI server binds to localhost in Compose.
