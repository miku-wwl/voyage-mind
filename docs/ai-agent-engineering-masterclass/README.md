# VoyageMind — AI Agent Engineering Masterclass

**From LLM Tool Calling to Planning, Evaluation, Optimization and Agent Learning**

This is the source-grounded learning edition for the frozen product release v2.0.0, source commit 78c1bb2f0093e4fb74411adb1cee2bfa43552d10. It expands the original 20-chapter overview into a 24-chapter engineering course with the 20 original diagrams and two source-grounded additions for reward design and end-to-end product flow. It preserves the distinction between code paths that can be run locally, historical live evidence, deterministic simulation, and research that was not executed.

## Learning route

- [Volume I — Foundations and Runtime](volumes/01-foundations-runtime.md)
- [Volume II — Planning and Reasoning](volumes/02-planning-reasoning.md)
- [Volume III — Memory and Multi-Agent Engineering](volumes/03-memory-multiagent.md)
- [Volume IV — Research Engineering](volumes/04-research-engineering.md)
- [Volume V — Agent Learning and Training](volumes/05-learning-deployment.md)
- [Volume VI — Capstone and Evidence Review](volumes/06-capstone-evidence.md)
- [Source Code Atlas](SOURCE_CODE_ATLAS.md)
- [Sixteen zero-cost learning labs](LEARNING_LABS.md)
- [Interview workbook and English portfolio pitches](AI_AGENT_INTERVIEW_WORKBOOK.md)
- [Advanced training feasibility roadmap](ADVANCED_TRAINING_ROADMAP.md)

## The 24 chapters

| Volume | Chapters |
|---|---|
| I | 01 LLM Engineering Fundamentals · 02 Chatbot, Workflow and Agent · 03 LangGraph Runtime · 04 Provider and Tool Contracts |
| II | 05 Direct Planning · 06 ReAct · 07 Plan-and-Execute · 08 OR-Tools Constraint Model · 09 Hybrid LLM + Solver · 10 Reflection and Replanning |
| III | 11 Typed Memory · 12 Embedding Retrieval · 13 Context Construction · 14 Multi-Agent Architectures |
| IV | 15 Tools, MCP and Browser Boundaries · 16 Real-World Route and Weather Evidence · 17 Evaluation Design · 18 Metrics and Failure Analysis |
| V | 19 DSPy Optimization · 20 Reward Design and CPU Policy Learning · 21 Contextual Bandit and LinUCB · 22 Agent Lightning and Advanced Training |
| VI | 23 End-to-End Product Architecture · 24 Production Reliability and Reproducibility |

## Build the book

From a clean checkout with Pandoc, Node.js, Chromium, and the Playwright module available:

~~~~powershell
python docs/ai-agent-engineering-masterclass/build_masterclass.py --pdf work/VoyageMind_AI_Agent_Engineering_Masterclass_CN.pdf
~~~~

The script fixes the release source SHA in the book metadata, renders embedded SVG assets into a standalone HTML document, and uses the repository's existing Playwright print helper. Build from a clean committed checkout; the script refuses a dirty tree. The PDF embeds both the fixed application source SHA and the committed learning source SHA.

The 16 labs default to fixtures, CPU or offline evidence. They do not call a paid model. Read each lab's execution class before running it. Fresh test execution is reported separately from historical live evidence.

## Published learning edition

- Release: https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0
- PDF: https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_CN.pdf
- Complete learning source and evidence archive: https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_Archive.zip
- Archive SHA-256 sidecar: https://github.com/miku-wwl/voyage-mind/releases/download/masterclass-v1.0.0/VoyageMind_AI_Agent_Engineering_Masterclass_Archive.zip.sha256

## Independent advanced-learning supplement

The separate [Advanced Agent Learning labs](../advanced-agent-learning/README.md) continue from the Masterclass with small from-scratch implementations, actual CPU parameter updates, and a randomly initialized causal language-model exercise. They are not replacements for this frozen 51-page edition or evidence of native Agent Lightning training. Download the [advanced-learning-v1.0.0 source and evidence release](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0).

The tag target, application baseline, PDF metadata, manifest, and archive publication record identify their exact commits and checksums.

## Scope

This learning release does not modify the product's v2.0.0 tag, Release assets, or container digests. The new study edition is published independently as masterclass-v1.0.0, with its own source SHA and a manifest; it is educational material, not a new product version.
