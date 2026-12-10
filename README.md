# VoyageMind

A local travel-planning workspace and AI agent research project. VoyageMind uses LangGraph to propose actions, OR-Tools to search for itineraries, and a separate validator to check the result against trip constraints.

The default workspace uses a fixture model, static reference data and a zero model budget. You can create a trip, view the resulting map and itinerary, change constraints, and inspect the persisted events in the browser.

## What it demonstrates

- **Agent engineering** — Tool calling, ReAct, plan-and-execute, reflection, memory and multi-agent strategies behind a FastAPI API.
- **Planning** — Route-aware optimization, weather-aware revisions, and recorded provenance for observations and estimates.
- **Reliable execution** — PostgreSQL-backed claims and checkpoint fencing. Fixed planning and evaluation slots recover from a hung executor. The activity view shows timed-out work, queue depth, and reserved model usage.
- **Budget governance** — Persisted reservations, request evidence, and an append-only usage ledger for opt-in live providers.
- **Verification** — React and shadcn/ui, isolated PostgreSQL and Chromium tests, pinned Docker images, and archived research with a recovery verifier.

## Run locally

With Docker Compose installed, build the checked-out source.

```sh
git clone https://github.com/miku-wwl/voyage-mind.git
cd voyage-mind
docker compose up --build --wait
```

Open [VoyageMind on localhost](http://127.0.0.1:4173). Choose the Auckland to Rotorua demo, run it in Fixture Model, and open the itinerary and agent events. Change the budget and replan to see the new revision. Use `docker compose down` to stop while keeping PostgreSQL data.

For published images, use the digest-pinned Compose attachment on the [latest stable release](https://github.com/miku-wwl/voyage-mind/releases/latest). See the [operations runbook](docs/OPERATIONS.md) for readiness, database backup, upgrade, and rollback.

## Engineering and learning

| Start here | What to follow |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Request, transaction, worker, checkpoint, tool and evaluation boundaries |
| [Development](docs/DEVELOPMENT.md) and [operations](docs/OPERATIONS.md) | Local testing, fixture configuration, and run recovery |
| [中文源码学习路线](docs/LEARNING_SOURCE_ATLAS.md) | Guided reading, including six PostgreSQL reliability labs |
| [Research index](docs/research/RESEARCH_INDEX.md) | Experiments, reproduced evidence, and methodological limits |
| [Historical evidence recovery](docs/learning/MANIFEST_SCOPE.md) | Restore and verify a study from Git or the published ZIP |

The [Chinese Masterclass](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0) and [Advanced Agent Learning](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0) are versioned learning editions. The [v2.0.0 evidence release](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0) includes the earlier textbook and research ZIP.

## Research scope

The bounded studies include a six-task live planning comparison, seeded error repair, memory and context evaluation, and CPU policy learning. The archive retains failed runs and inconclusive findings. The three-seed TinyLM study preserves an independent held-out grammar test and its unigram comparison.

VoyageMind is designed for local, single-user research. Public route and weather sources have usage limits. Prices and availability in the fixture workspace are estimates. Independent human review, GPU training and native Agent Lightning optimization remain open research. Review the [research limitations and costs](docs/research/RESEARCH_INDEX.md) before interpreting the results.

The UI draws on [shadcn-admin](https://github.com/satnaing/shadcn-admin). See [license notices](THIRD_PARTY_NOTICES.md) for attribution.
