# Agent runtime

## Graph

The production graph in `backend/app/agent/runtime.py` is:

```text
START → select_tools → execute_tools ─┐
                 └→ draft_candidate → optimize → validate
                                                  ├→ finish → END
                                                  └→ replan (bounded once) → optimize
```

`select_tools` calls the configured fixture model or OpenAI-compatible chat model with the registered tools. It enforces step and tool-call limits. `execute_tools` validates arguments using each tool's Pydantic schema, records source/data-mode metadata, and returns tool results as messages. `draft_candidate` requires origin/destination/date details and either uses the live model's structured candidate proposal or deterministic fixture candidate selection. OR-Tools creates the itinerary; `validate` independently checks the saved candidate. One failed validation can trigger a bounded candidate revision before the final result.

The fixture is not a fixed itinerary response. It deterministically selects actual registry tool calls from the request and observations; the same graph then optimizes and validates. The deterministic OR-Tools evaluation strategy is a separate solver-only baseline.

## State

`AgentState` carries a schema version, run/trip IDs, normalized request, LangChain messages, step/tool counts, tool observations, injected test-only failure counters, candidate cities, assumptions, itinerary, validation checks, missing fields, replan count, status, and failure reason. Tool observations include arguments, output summary, result status, duration, data mode, and a source reference.

The UI shows observable event and tool summaries, not hidden model reasoning. Transient failures in the evaluation harness are injected in-process, recorded as failed tool calls, and retried by the fixture agent once before it proceeds.

## Registered travel tools

| Tool | Data mode | Purpose |
| --- | --- | --- |
| `search_destinations` | `STATIC_REFERENCE_DATA` | Search the bounded New Zealand reference catalog |
| `search_places` | `STATIC_REFERENCE_DATA` | Return a city's reference point |
| `get_place_details` | `STATIC_REFERENCE_DATA` | Return coordinates and Wikidata CC0 provenance |
| `get_route_options` | `SIMULATED_DATA` | Return deterministic route illustration and estimated cost/time |
| `search_accommodation` | `SIMULATED_DATA` | Return a synthetic lodging estimate |
| `search_flights` | `SIMULATED_DATA` | Return a synthetic flight estimate |

The route line is a straight-line illustration, not a routed road path. The environment performs no booking, payment, dynamic website use, or travel API calls.

## Persistence and recovery

Every production run uses the PostgresSaver with `thread_id=run_id`. Cancellation is checked at a graph boundary and recorded as a LangGraph interrupt. The API exposes explicit cancellation and resume endpoints; resumption continues from the stored graph checkpoint after the caller requests it. Tests exercise Postgres checkpoint interruption and resume. There is no distributed worker, lease, or automatic resume after a process crash.

## Live provider boundary

`OPENAI_COMPATIBLE` uses `langchain-openai`, a configured API base/key, timeout, and output-token bound. The live adapter and tool binding exist, but were not exercised with an actual provider because the project budget is USD 0 and no API key was authorized. A successful fixture run does not measure live model planning quality, token use, or cost.
