# Research roadmap

This file records follow-on experiments. They are not claimed as implemented in v0.1.0.

## v0.2 — Planning strategies

Compare ReAct, plan-and-execute, and bounded reflection. Evaluate LLM-only candidate plans against the current LLM plus OR-Tools approach on a held-out suite; record tool trajectories, constraint violations, latency, and spend where a separately authorized live-model budget exists.

## v0.3 — Memory and context

Study short-term state, confirmed user preferences, retrieval and context compression. Add semantic retrieval such as pgvector only when a measured need supports it; distinguish explicitly confirmed memory from single-trip constraints and model inferences.

## v0.4 — Multi-agent coordination

Compare the single-agent graph with a supervisor and narrowly scoped transport, lodging, destination, budget, and independent-validator agents. Measure coordination cost and reliability against the single-agent baseline.

## v0.5 — Real read-only environments

Investigate MCP, browser use, tool discovery, and verified read-only travel data sources. Keep sources, freshness, license, access limits, and synthetic/live modes visible. Do not add booking or payment tools as a side effect of read-only research.

## v0.6 — Agent optimization

Study DSPy or equivalent prompt/tool-selection optimization, trajectory review, and feedback-driven improvement. Keep prompts, datasets, solver configuration, and evaluation hashes versioned.

## v1.0 — Agent learning

Only after stable datasets and evaluation: examine reward design, credit assignment, Agent Lightning, and reinforcement-learning approaches. Report prompt optimization, memory adaptation, policy changes, and actual model-weight training as different methods. Compute, model access, and spend require separate planning and authorization.
