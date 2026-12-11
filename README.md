# VoyageMind

**A constraint-aware travel planner and AI agent engineering platform.**

VoyageMind combines a LangGraph agent runtime with registered travel tools, PostgreSQL-backed execution, OR-Tools planning, and an independent constraint validator. Its local fixture journey lets you create, revise, and inspect a trip without sending paid model requests.

[Latest stable release](https://github.com/miku-wwl/voyage-mind/releases/latest) · [Architecture](docs/ARCHITECTURE.md) · [Development](docs/DEVELOPMENT.md) · [中文源码学习路线](docs/LEARNING_CN.md)

## Product overview

VoyageMind is more than an LLM API wrapper. It persists each trip revision, agent run, event, evaluation result, checkpoint, and model usage record. The planner can reject infeasible requests, explain missing information, or produce a candidate that is checked against hard constraints before it becomes the saved itinerary.

The default source-build configuration uses a fixture model, simulated reference data, and a zero model budget. Open the local browser, create the Auckland to Rotorua demo, run the agent, then inspect the route, revisions, and activity feed.

Product mode is the default workspace. Research mode remains an explicit optional workspace for the published research dashboard, evaluations, and learning labs; it is covered by dedicated navigation tests and linked from product demonstrations.

## Capabilities

- LangGraph tool calling, bounded ReAct and plan-and-execute flows, reflection, memory, and multi-agent coordination.
- OR-Tools itinerary optimization followed by independent constraint validation.
- PostgreSQL-backed run claims, leases, checkpoints, recovery state, and persisted SSE events.
- Budget reservations and an append-only model usage ledger for explicitly configured live providers.
- Offline evaluations, runtime metrics, route and weather adapters, and reproducible research records.
- React and shadcn/ui frontend, FastAPI backend, Alembic migrations, Docker Compose, and CI security scans.

## Quick start

Requirements: Docker Compose v2.

    git clone https://github.com/miku-wwl/voyage-mind.git
    cd voyage-mind
    docker compose up --build --wait

Open [http://127.0.0.1:4173](http://127.0.0.1:4173). Create a fixture trip and inspect its itinerary and agent activity. PostgreSQL data remains in the named Compose volume when containers stop. The published digest-pinned deployment steps are in [Deployment](docs/DEPLOYMENT.md).

## Architecture

The browser calls the FastAPI routes using JSON and Server-Sent Events. PostgreSQL owns durable runs and evidence. Fixed worker slots execute LangGraph planning and evaluation. Registered tools feed observations into memory and context assembly; the OR-Tools solver proposes an itinerary and a separate validator checks it.

See the [architecture and transaction diagrams](docs/ARCHITECTURE.md), [operations runbook](docs/OPERATIONS.md), and [deployment guide](docs/DEPLOYMENT.md).

## Engineering and verification

The repository keeps the application, active regression tests, locked dependencies, deployment files, and current maintenance commands. CI covers backend and frontend checks, PostgreSQL migrations and integration tests, Chromium, dependency audits, secret scanning, image health, and Trivy scans. Historical research and learning integrity checks run against the fixed v2.2.0 source tree; they are not copied into the current product checkout.

The maintained commands are documented in [Development](docs/DEVELOPMENT.md). Run a no-cost reliability lab with:

    python tools/voyagemind.py lab hang

## Research and learning

VoyageMind contains bounded empirical studies, including real low-sample agent comparisons and CPU-only synthetic policy experiments. Results include ties, negative outcomes, and cases where an effect could not be estimated. They do not establish general superiority over other agents.

- [Research findings and limits](docs/RESEARCH.md)
- [Chinese source learning path and six reliability labs](docs/LEARNING_CN.md)
- [Archive and recovery instructions](docs/ARCHIVE.md)
- [Chinese AI Agent Engineering Masterclass](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0)
- [Advanced Agent Learning edition](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0)
- [v2.0.0 research evidence release](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0)

## Limitations

VoyageMind is a local research-oriented planning product, not a booking or payment service. Lodging and flight values in fixture mode are simulated. Public route and weather services have their own usage and licensing rules. Live provider quality and cost depend on the configured provider. GPU-scale model training and independent human blind review were not performed; the original full research scope remains PARTIAL_GO.
