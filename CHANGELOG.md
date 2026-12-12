# Changelog

## 2.2.3

- Read evaluation runs and results in one PostgreSQL MVCC snapshot without taking a shared row lock, preserving polling and export consistency during execution writes.
- Anchor each local worker lease watchdog to that claim's renewal time so serial dispatcher work cannot expire a newer database lease early.

## 2.2.2

- Complete PR #24 repository consolidation and align the release version across backend, frontend, Compose, and image metadata.
- Remove 35 verified duplicate historical-usage working copies while retaining the immutable v2.2.0 Git objects and original recovery manifest.

## 2.2.1

- Correct the New Trip help card to describe the current local fixture mode.
- Keep historical research, textbook sources, and experiment runners in immutable v2.2.0 history while preserving the original manifests and validation gates.
- Replace vulnerable transitive `orjson` with the temporary `meteorjson` compatibility layer and keep dependency auditing enabled against the locked environment.

## 2.1.0

- Persist product execution before dispatch and reconcile expired ownership in PostgreSQL. Unstarted attempts can be reclaimed once. Interrupted work retains tool, checkpoint and accounting evidence.
- Split trip, run, evaluation, travel workspace and memory routes by domain. Keep the existing request contracts and add cancellation for offline evaluations.
- Provide byte-verified recovery for archived historical research from the immutable Git revision or release ZIP. Retain the frozen Product Manifest and historical learning editions.
- Add a CPU TinyLM follow-up with disjoint sentence templates and context windows. The frozen toy model improves training fit and underperforms the unigram baseline on held-out templates.

## 2.0.1

- Protect the current itinerary when planning and replanning overlap. Concurrent Plan requests for one revision share an active run.
- Preserve the last streamed event when a run finishes during a poll. Observation setup errors now finish the run with a safe error message.
- Refresh the trip, revision history and run detail when the event stream reports completion.
- Limit retained in-process traces and remove unused UI modules. Keep recovery pointers for archived evidence.
- Check TinyLM next-token metrics per token and reject overlapping evaluation windows when a replay requires disjoint windows. Retain the original experiment and its overlap limitation.
- Publish release-specific Docker Compose instructions and scan the exact image builds before distribution.

## 2.0.0

VoyageMind is a local-first, research-oriented travel-planning agent with an autonomous constraint-aware planning workflow.

- Added and validated LangGraph tool-calling, ReAct, Plan-and-Execute, reflection, memory, context-engineering, and multi-agent strategies.
- Added independent constraint validation, OR-Tools hybrid planning, route-aware feasibility, weather-aware replanning, and persisted itinerary revisions.
- Added PostgreSQL persistence, an inspectable React UI, fixture-first operation, idempotent model operations, atomic budget reservation, and an append-only usage ledger.
- Preserved the completed bounded research record, including positive, negative, and non-estimable findings. Six-task strategy and live prospective results are pilots, not general performance claims.
- Reports 555 historical DeepSeek API requests and USD 0.318936 estimated cumulative token cost; this is not a provider invoice and is not an independent-task count.
- Keeps native Agent Lightning optimization, GPU LLM weight training, independent blind human review, and AWS historical billing as separate follow-up work. Their status remains explicit; the product release does not claim these studies completed.

The product uses fixture model and simulated reference data by default, makes no paid model request without explicit credentials and positive budget limits, and does not book travel.
