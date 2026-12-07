# VoyageMind v1.0.0 Research Results

## Planning strategy comparison

`planning-research-v2` has 136 authored synthetic scenarios: 34 each in TRAIN, DEVELOPMENT, VALIDATION, and HELD_OUT_TEST. Five fixture strategies ran once each on TRAIN and VALIDATION, for 10 runs and 340 scenario rows. Each run has 26 scorable cases and 8 `NOT_TESTED` cases. No model API was called; routes, schedules, prices, and model behavior are synthetic or deterministic.

| VALIDATION strategy | Scorable success | Mean reward | Mean tool calls |
| --- | ---: | ---: | ---: |
| Deterministic OR-Tools baseline | 24/26 (92.31%) | 0.9548 | 0.000 |
| LangGraph fixture agent | 24/26 (92.31%) | 0.8896 | 3.115 |
| Parallel research workers | 24/26 (92.31%) | 0.8896 | 3.269 |
| Sequential specialists | 24/26 (92.31%) | 0.8896 | 3.269 |
| Supervisor and workers | 24/26 (92.31%) | 0.8813 | 3.269 |

All alternatives tied the deterministic baseline on task success across the 26 paired VALIDATION cases: 0 improvements, 0 regressions, and 26 ties. The deterministic baseline had the highest mean reward and used no tools. Statistical significance was not computed. This small fixture study does not support a claim that agent complexity improves planning quality.

The two historical transport-availability cases, `lab-validation-13-01` and `lab-validation-13-02`, are failures in the frozen run data. The original implementation reports solver `OPTIMAL` while failing to preserve the requested unknown transport availability. The source defect is fixed in a later development change; the historical CSV/JSON remain unchanged and must not be rewritten as a passing v1.0 result.

## Memory and context

The `memory-context-v1` fixture has eight synthetic scenarios and crosses four memory with four context strategies, for 128 offline rows and zero model calls. On these eight authored cases, `SEMANTIC_MEMORY + RELEVANT_MEMORY_RETRIEVAL` reported 100% task success, preference recall, retrieval accuracy, and constraint preservation, with 63.92% estimated context reduction. “Semantic” retrieval is deterministic keyword overlap; token counts are character-derived estimates. The result does not establish embedding-backed semantic retrieval quality.

## Multi-agent

The v0.4 fixture study completed 72/72 scenarios for all compared strategies without measured hard-constraint violations. Task success did not improve with more workers; agent-node work increased. Parallel efficiency is a local deterministic scheduling diagnostic, not live model or cloud parallelism evidence. The comparable v1.0 VALIDATION study likewise found no task-success advantage and higher tool use for multi-agent strategies.

## Reward, experience, and learning

The reward contract is `voyagemind-reward-v1`, bounded to `[-1, 1]`; observed hard-constraint violations trigger a non-compensable `-1.0` gate, and components without evidence are omitted. A script audited 130 synthetic TRAIN experiences for provenance and reward bounds; the approval was automated, not human review. The frozen tabular reward router selected the deterministic baseline for every category. On VALIDATION it matched the baseline at 24/26 success and mean reward 0.9548; no improvement was measured. Experience-guided replay reused stored outcomes and was not a new trajectory or online learning.

## DSPy, Agent Lightning, and live models

DSPy/GEPA preparation exists, but live optimization was `NOT_EXECUTED`: no optimized prompt, live validation, or provider cost was produced. The Agent Lightning handoff marks all fixture rows ineligible for native training. No native rollout/trainer, GPU/cloud training, or model-weight update was executed. Live LLM validation was `NOT_TESTED`, and live model API calls/cost were 0/US$0.

## Data and inference limits

All scenarios are project-authored synthetic tasks. The 8 untested rows in each planning run cover adversarial tool content, stale/incomplete data, memory precedence, and context relevance budget. They are not successes. `HELD_OUT_TEST` remains sealed for these recorded runs, but its source is public, so it is not a blind set. The one-run-per-strategy design, small samples, synthetic observations, and lack of significance analysis limit inference.
