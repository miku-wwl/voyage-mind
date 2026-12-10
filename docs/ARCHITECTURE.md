# VoyageMind architecture

A planned trip has three related records. The request and current itinerary belong to `Trip`, the versioned request and itinerary to `TripRevision`, and the graph run and its execution history to `AgentRun`. Keeping them separate lets an older run finish with evidence while a newer revision remains the displayed itinerary.

## Runtime and data

```mermaid
flowchart LR
    Browser["React / shadcn UI"] -->|"JSON and SSE"| API["FastAPI domain routers"]
    API -->|"commit trip / run / revision"| DB[("PostgreSQL")]
    API -.->|"post-commit wakeup hint"| Worker["Dispatcher and process watchdog"]
    Worker -->|"claim and renew"| DB
    Worker -->|"two fixed subprocess slots"| Agent["LangGraph planning"]
    Worker -->|"one fixed subprocess slot"| Eval["Offline evaluation"]
    Agent --> Tools["Tool registry and scoped providers"]
    Agent --> Memory["Memory and context assembly"]
    Agent --> Solver["OR-Tools and independent validation"]
    Agent -->|"fenced checkpoint and trace writes"| DB
    Eval -->|"results plus terminal status"| DB
    Agent -->|"reserve / settle"| Ledger["Usage Ledger"]
    Ledger --> DB
```

Use [trip routes](../backend/app/api/trips.py) to follow the HTTP transaction. [Planning execution](../backend/app/execution/planning.py) owns graph dispatch and trip updates. [Run routes](../backend/app/api/runs.py) read persisted events and stream them in ID order. [Evaluation execution](../backend/app/evaluation/execution.py) stages case results and commits the result set with its final status.

### Which records own the data?

| Record | Owns |
|---|---|
| Trip and TripRevision | Current request, revision boundary, persisted itinerary |
| AgentRun, AgentEvent, ToolCallRecord | Product execution identity, status and visible run history |
| LangGraph checkpoint tables | Graph state under the Run ID, including explicit cancellation checkpoints |
| EvaluationRun and EvaluationResult | Benchmark configuration, result set and provenance |
| ModelCallAttempt, ModelBudgetCampaign, ModelBudgetBatch, ModelUsageLedgerEvent | Provider attempt, reconciled or held spend, campaign and batch caps, and append-only trail |
| MemoryRecord | Provenance, confidence, validity and user confirmation for remembered facts |

See the [SQLAlchemy models](../backend/app/persistence/models.py), [durable execution migration](../backend/migrations/versions/20261210_0008_durable_execution.py), and [deadline migration](../backend/migrations/versions/20261210_0009_execution_deadlines.py).

## Claim, start and recover

The POST commits a queued run before returning 202. Each dispatcher takes a row using PostgreSQL `FOR UPDATE SKIP LOCKED`, increments the attempt and assigns a lease of up to 30 seconds. Renewal stays within the whole-run deadline. The worker locks the trip then the run and commits a separate start marker before graph or provider activity. Operation messages over private process pipes let the watchdog terminate a stalled executor even when the dispatcher is waiting for PostgreSQL.

```mermaid
stateDiagram-v2
    [*] --> Queued: API commit
    Queued --> Claimed: durable attempt and lease
    Claimed --> Started: mark execution started
    Claimed --> Queued: lease expired before start, one retry
    Claimed --> Interrupted: repeated unstarted loss
    Started --> Terminal: fenced result and event commit
    Started --> Interrupted: worker loses its lease
    Started --> TimedOut: an operation or job reaches its deadline
    Queued --> Cancelled: cancel before work
    Started --> Cancelled: cooperative cancellation or forced stop
    Cancelled --> Queued: user resumes a cooperative checkpoint
```

In the database, claimed and started both use `running`. `execution_started` distinguishes the boundary. An interrupted or timed-out run reports `failed` with a separate recovery status. Checkpoint writes fence against the same run and attempt in their own PostgreSQL transaction. Event, tool, evaluation and itinerary writes also check execution ownership. A fresh Plan can reuse the saved revision after interruption. Explicit Resume uses a cooperative checkpoint on the same revision. The [real process test](../backend/tests/test_durable_crash.py) stops an API process with queued, claimed and active work. The [watchdog tests](../backend/tests/test_execution_watchdog.py) verify slot reclamation and stale checkpoint rejection.

### Transaction boundaries

```mermaid
sequenceDiagram
    participant A as API
    participant P as PostgreSQL
    participant W as Worker
    participant B as Budget ledger
    A->>P: Commit trip revision plus queued run
    A-->>A: Return 202
    W->>P: Claim attempt and lease
    W->>P: Commit start marker
    W->>B: Reserve before a live request
    W->>B: Settle confirmed usage
    W->>P: Check ownership and revision, commit result plus terminal event
    A->>P: Read status then new SSE events
```

The graph can report validation success before a trip update. The terminal event is written by the database transaction that commits status. Reservations whose outcome is uncertain remain fully held. Recovery moves eligible records to `UNKNOWN` while preserving call identity and evidence, then blocks new live reservations under that campaign. An interrupted execution never starts an automatic replacement for a possibly sent model request. The external provider may have received a request whose response was lost.

SSE events remain ordered by their durable IDs. A local wakeup after a commit reduces polling delay. The stream retains a database polling fallback for other API processes and reconnects use the last observed event ID. See the [runbook](OPERATIONS.md) for readiness and queue diagnostics.

## Tool, memory and study boundaries

The [tool registry](../backend/app/tools/registry.py) supplies approved adapters. The [memory context builder](../backend/app/memory/context.py) combines current constraints and retrieved provenance. The [response and budget paths](../backend/app/agent/budget.py) meter opted-in live calls. The [dataset loader](../backend/app/evaluation/datasets.py) enforces evaluation split selection. Recovery ownership applies to explicitly managed product runs. Historical script and DSPy ledger anchors retain their independent lifecycles.

[Recovering research evidence](learning/MANIFEST_SCOPE.md) is a separate read-only source workflow. The verifier compares retained or recovered bytes to the fixed Product Manifest and verifies archive paths against the immutable source. [PostgreSQL queue-lock semantics](https://www.postgresql.org/docs/18/sql-select.html)
