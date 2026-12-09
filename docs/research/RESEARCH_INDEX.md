# VoyageMind research index

[Stable product and final acceptance](../FINAL_DELIVERY.md) · [Masterclass](../ai-agent-engineering-masterclass/README.md) · [Advanced Learning](../advanced-agent-learning/README.md) · [Independent audit](../audit/README.md)

| Study | Evidence | Result and scope |
| --- | --- | --- |
| Planning and live tool calls | [Frozen experiment index](../../research/results/final-freeze-2026-12-08/EXPERIMENT_INDEX.json) | Fixture regression and bounded live pilot evidence |
| Memory and multi-agent | [Gate E raw results and ledgers](../../research/results/v1.1.0/README.md) | Six paired cases per multi-agent strategy. Direct 4/6, Sequential, Supervisor and Parallel each 6/6. Tools and solver access differ across arms. |
| Reflection | [Natural-error rows](../../research/results/v1.1.0/REFLECTION_NATURAL_ERROR_V1.json) | Eight initial successes and zero natural errors. Natural repair rate is unavailable. |
| DSPy | [Optimizer results](../../research/results/v1.1.0/closure-2026-12-08/DSPY_OPTIMIZATION_RESULTS.json) | Validated stage selected the same prompt and scored 0.9201 before and after. |
| CPU learning | [V3 LinUCB](https://github.com/miku-wwl/voyage-mind/blob/78c1bb2f0093e4fb74411adb1cee2bfa43552d10/research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V3.json) · [Experience study](https://github.com/miku-wwl/voyage-mind/blob/78c1bb2f0093e4fb74411adb1cee2bfa43552d10/research/results/v1.1.0/closure-2026-12-08/EXPERIENCE_GUIDED_EXECUTION_V1.json) | Synthetic V3 reward improved over fixed Hybrid. Experience guidance underperformed its no-experience comparator. |
| TinyLM supplement | [Held-out grammar split](../advanced-agent-learning/supplement/README.md) | Across three fixed seeds the fitted model scored below an add-one unigram on sealed strings without exact context or target-window overlap. |
| Agent Lightning | [Native rollout](../../research/results/v1.1.0/closure-2026-12-08/AGENT_LIGHTNING_LIVE_ROLLOUT_V1_RESULTS.json) | One model call, three tool events, one reward event, zero eligible trajectories and optimizer steps. |
| Route and weather | [Dynamic replanning evidence](../../research/results/v1.3.0/REAL_ROUTE_WEATHER_DYNAMIC_REPLAN_2026-12-08.json) | Saved real observations, a simulated baseline and a persisted revision. |
| Prospective study | [Final six-case rows](../../research/results/final-freeze-2026-12-08/LIVE_PROSPECTIVE_RESULTS_V1_FINAL.json) | Both arms 6/6 on the same six proposals. See the [scoring correction](../audit/RESEARCH_CORRECTIONS.md). |
| CPU learning labs | [Sources and checkpoints](../advanced-agent-learning/README.md) | Actual parameter changes on synthetic data. TinyLM evaluation windows overlap the training set. |

## Verify and reproduce

- [Offline commands and frozen provenance](REPRODUCIBILITY.md).
- [Final research report](../../research/results/final-freeze-2026-12-08/FINAL_RESEARCH_REPORT.md) and [product manifest](../../research/manifest/FINAL_RESEARCH_EVIDENCE_MANIFEST.json). The final report records its original pre-publication snapshot.
- [Historical v1.0.0 experiment exports](../../research/results/v1.0.0/README.md), [v1.1.0 study stages](../../research/results/v1.1.0/README.md), and the [full original index at v2.0.0](https://github.com/miku-wwl/voyage-mind/blob/v2.0.0/docs/research/RESEARCH_INDEX.md). Earlier failures and negative results remain part of the evidence.
- [Archive recovery map](../audit/ARCHIVED_ASSETS.csv) and [restoration instructions](../audit/README.md#restore-archived-files).

Use a disposable database and Fixture mode for ordinary reproduction. The original research scope remains `PARTIAL_GO`. Unexecuted advanced training and independent human review remain recorded in the limitations.
