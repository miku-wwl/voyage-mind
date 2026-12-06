# VoyageMind × Agent Lightning Integration Contract

**Research checked:** 2026-12-07  
**Integration status:** `PARTIAL` — handoff envelope and reward adapter implemented; native rollout training is not available from the fixture traces.  
**Model-weight training:** `NOT_EXECUTED`.

## Upstream snapshot

The current upstream release is Agent Lightning `v1.0.3` (tag `cbc56e4`). Its package metadata declares Python `>=3.12` and the MIT license. VoyageMind uses Python 3.13.9, but does not add Agent Lightning as an application dependency: the research adapter is deliberately a versioned boundary, not a second agent runtime.

The v1 architecture consists of an API Gateway, rollout controller, and customized trainer. A rollout has input/metadata/status and append-only events such as `model_request`, `reward`, and custom diagnostics. The OpenAI-compatible proxy records prompt/response token IDs and chosen-token log probabilities for model requests; the trainer converts those captured requests and rewards into VERL training samples.

## Resource and platform fit

Agent Lightning's current single-node training setup requires NVIDIA CUDA 12.9 or 13.0 and a compatible pinned `verl`/`vllm` stack. The official quick start uses one A100; it says the local runner is not supported on native Windows and should run from Linux, such as WSL. The base framework is small, but its real rollout-driven policy updates still depend on the GPU training stack. This workstation has no NVIDIA GPU, and adding that stack would consume substantial disk and is outside this stage's authorization. No W&B account, GPU, cloud runner, external model endpoint, or Agent Lightning service was used.

## VoyageMind handoff format

`GET /api/learning/agent-lightning/export/{evaluation_run_id}` emits one JSON object per line using `voyagemind.agent-lightning-rollout-handoff.v1`. Exports require an evaluation run explicitly selected on TRAIN. Each record contains:

- Dataset version/hash, TRAIN scenario ID/category, synthetic-data mode, strategy, and source revision.
- Allowlisted observable transition and tool-name/status summaries, plus the versioned scalar reward.
- No user request text, raw tool arguments, private trip data, hidden reasoning, or HELD_OUT_TEST cases.
- `training_eligible: false` and explicit reasons when model requests, token IDs, log probabilities, or real model traces are absent.

This envelope is a VoyageMind integration contract, **not** a native Agent Lightning API payload or a VERL training row. Fixture evaluations make zero model calls, so exporting them cannot produce valid policy-training samples. No fake model-request events are synthesized. Offline tests verify the envelope, TRAIN-only boundary, and omission of private arguments; they do not install or run Agent Lightning or VERL.

## Native integration contract for a future authorized experiment

1. Route an authorized model provider through the Agent Lightning OpenAI-compatible proxy so captured requests include the original token-level training data.
2. Attach the VoyageMind reward scalar as a rollout reward event only after independent itinerary validation and reward-version recording.
3. Use public/synthetic TRAIN prompts and a separately governed VALIDATION set; keep HELD_OUT_TEST sealed until a candidate and protocol are frozen.
4. Record the exact model, tokenizer, proxy, agent source, tools, dataset hash, reward version, budgets, and split in the run manifest.
5. Run VERL updates only in an explicitly authorized Linux/CUDA environment. Validate against the frozen validation set before any held-out access.

No step above is enabled by this adapter. A real experiment still requires a legally authorized model, appropriate hardware/runtime, data-policy review, and a separate cost approval if any service is billed.

## Sources

- [Agent Lightning releases](https://github.com/microsoft/agent-lightning/releases) — latest upstream release/tag.
- [v1.0.3 package metadata](https://github.com/microsoft/agent-lightning/blob/v1.0.3/pyproject.toml) — Python requirement and package license.
- [v1.0.3 MIT license](https://github.com/microsoft/agent-lightning/blob/v1.0.3/LICENSE).
- [Official installation guide](https://microsoft.github.io/agent-lightning/stable/00-installation/) — CUDA and VERL setup.
- [Official quick start](https://microsoft.github.io/agent-lightning/stable/01-quick-start/) — single-A100 example and native-Windows limitation.
- [Official basics](https://microsoft.github.io/agent-lightning/stable/05-basics/) — gateway, rollouts, model-request/reward events, proxy capture, and trainer flow.
