# Architecture

A planned trip has three related records. The request and current itinerary belong to Trip, the versioned request and itinerary to TripRevision, and graph execution plus history to AgentRun. An older run can retain its evidence while a newer revision is displayed.

## Runtime and data flow

~~~mermaid
flowchart LR
    Browser["React / shadcn UI"] -->|"JSON and SSE"| API["FastAPI domain routers"]
    API -->|"commit trip, run, revision"| DB[("PostgreSQL")]
    API -.->|"post-commit wakeup hint"| Worker["Dispatcher and process watchdog"]
    Worker -->|"claim and renew"| DB
    Worker -->|"two fixed subprocess slots"| Agent["LangGraph planning"]
    Worker -->|"one fixed subprocess slot"| Eval["Offline evaluation"]
    Agent --> Tools["Tool registry and scoped providers"]
    Agent --> Memory["Memory and context assembly"]
    Agent --> Solver["OR-Tools and independent validation"]
    Agent -->|"fenced checkpoint and trace writes"| DB
    Eval -->|"results plus terminal status"| DB
    Agent -->|"reserve and settle"| Ledger["Usage Ledger"]
    Ledger --> DB
~~~

Follow [trip routes](../backend/app/api/trips.py) for the HTTP transaction, [planning execution](../backend/app/execution/planning.py) for graph dispatch, [run routes](../backend/app/api/runs.py) for persisted events and SSE, and [evaluation execution](../backend/app/evaluation/execution.py) for case results and terminal status.

## Data ownership

| Record | Owns |
|---|---|
| Trip and TripRevision | Current request, revision boundary, persisted itinerary |
| AgentRun, AgentEvent, ToolCallRecord | Run identity, status, and visible run history |
| LangGraph checkpoint tables | Graph state under the Run ID, including explicit cancellation checkpoints |
| EvaluationRun and EvaluationResult | Evaluation configuration, result set, and provenance |
| ModelCallAttempt, ModelBudgetCampaign, ModelBudgetBatch, ModelUsageLedgerEvent | Provider attempts, held or reconciled spend, budget caps, and append-only trail |
| MemoryRecord | Provenance, confidence, validity, and user confirmation |

See the [SQLAlchemy models](../backend/app/persistence/models.py), [durable execution migration](../backend/migrations/versions/20261210_0008_durable_execution.py), and [deadline migration](../backend/migrations/versions/20261210_0009_execution_deadlines.py).

## Claim, start, and recovery

The API commits a queued run before returning. Dispatchers claim rows with PostgreSQL row locks and leases. A start marker separates a claimed task from one that may have performed external work. Attempt identity and transactional fencing prevent stale workers from publishing checkpoints, events, evaluation results, or itineraries.

~~~mermaid
stateDiagram-v2
    [*] --> Queued: API commit
    Queued --> Claimed: claim attempt and lease
    Claimed --> Started: commit execution boundary
    Claimed --> Queued: lease expires before start
    Claimed --> Interrupted: bounded retry exhausted
    Started --> Terminal: fenced result and event commit
    Started --> Interrupted: executor loses ownership
    Started --> TimedOut: operation reaches deadline
    Queued --> Cancelled: cancel before work
    Started --> Cancelled: cooperative cancel or forced stop
    Cancelled --> Queued: explicit resume from checkpoint
~~~

Claimed and started records share the database running status; execution_started records the boundary. A possibly sent provider request is never automatically repeated after process loss. Its reservation remains held until matching response evidence permits settlement.

## Transaction boundaries

~~~mermaid
sequenceDiagram
    participant API
    participant PG as PostgreSQL
    participant Worker
    participant Budget
    API->>PG: Commit trip revision and queued run
    API-->>API: Return accepted response
    Worker->>PG: Claim attempt and lease
    Worker->>PG: Commit execution start marker
    Worker->>Budget: Reserve before live request
    Worker->>Budget: Settle confirmed usage
    Worker->>PG: Fence owner, commit result and terminal event
    API->>PG: Read status and ordered SSE events
~~~

SSE events use durable IDs. Local notifications reduce same-process delay; database polling supports other API processes and missed notifications. The tool registry validates inputs and records provenance. The solver produces candidates that an independent validator checks against hard constraints.

Historical experiment code and data are not runtime dependencies. Their fixed source, manifests, and recovery commands are described in [Archive](ARCHIVE.md). Research claims and limits are summarized in [Research](RESEARCH.md).
