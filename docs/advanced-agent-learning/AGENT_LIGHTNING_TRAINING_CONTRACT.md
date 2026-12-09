# Agent Lightning v1.0.3 Training Contract Audit

## Conclusion

**Native optimization is blocked by the actual runtime and data contract.** The previous VoyageMind native live rollout remains valid evidence of an instrumented run, but its 14 events, 3 tool events and 1 reward event were not a training-eligible trajectory: `IS_TRAIN=false`, native optimizer steps `0`, and LLM weight updates `0`. No repeated live rollout was run.

The current synthetic typed trajectory set is useful for task/reward and split-contract review. It is not a native Agent Lightning language-model training sample and is deliberately missing token IDs and log probabilities.

## Pinned upstream contract

The audit is pinned to Agent Lightning `v1.0.3`, not current `main`.

1. A training job uses the Gateway, Rollout Controller, and Customized Trainer. The Trainer creates rollouts; the Controller executes the agent; the Gateway associates append-only events with a rollout; the Trainer converts completed model requests and rewards to VERL samples and performs policy optimization.
2. A rollout is one agent execution, not itself a training sample. The Gateway's model proxy records prompt token IDs, response token IDs, and chosen-token log probabilities for `model_request` events. Rollout-level reward is separately attributed to that execution.
3. Consecutive agent turns can be merged only when token histories are continuous. The conversion also uses response masks, log probabilities and rollout rewards. Plain text/tool-call JSON alone does not reconstruct these values faithfully.
4. The tagged installation guide calls for a single-node NVIDIA CUDA environment (12.9 or 13.0), with VERL 0.7.1/0.8.0 and a locally built FlashAttention 2.8.3 stack. The v1.0.3 `pyproject.toml` labels its `verl-cpu` dependency group as a lint/type-check environment and explicitly says it is not a training environment.
5. The pinned prose guide and `scripts/setup_verl.sh` disagree about `vllm` for VERL 0.8.0 (0.20.2 vs 0.22.0). No stack was installed; resolve this against an upstream-supported smoke recipe before a future campaign.
6. Upstream documents W&B telemetry uploads as the default. A future private study must explicitly select an authorized local/offline logger or approve and verify telemetry first.

Official pinned sources:

- [v1.0.3 installation guide](https://github.com/microsoft/agent-lightning/blob/v1.0.3/docs/00-installation.md)
- [v1.0.3 architecture, rollout, model-request and trainer flow](https://github.com/microsoft/agent-lightning/blob/v1.0.3/docs/05-basics.md)
- [v1.0.3 setup script](https://github.com/microsoft/agent-lightning/blob/v1.0.3/scripts/setup_verl.sh)
- [v1.0.3 VERL entrypoint](https://github.com/microsoft/agent-lightning/blob/v1.0.3/agentlightning/verl/entrypoint.py)
- [v1.0.3 rollout-to-training adapter](https://github.com/microsoft/agent-lightning/blob/v1.0.3/agentlightning/verl/rollout_adapter.py)
- [v1.0.3 package metadata and `verl-cpu` explanation](https://github.com/microsoft/agent-lightning/blob/v1.0.3/pyproject.toml)

## VoyageMind readiness matrix

| Contract element | Current evidence | Status for native optimization |
|---|---|---|
| Task input and typed state | Synthetic train/dev/sealed-eval scenario records are prepared | Present as offline fixture data |
| Allowed tools and visible observations | Typed fields in the synthetic data | Present, not produced by an Agent Lightning rollout |
| Candidate/action and terminal status | Scripted deterministic fixture actions | Present for contract teaching only |
| Independent validation and reward | Separate local validator/reward function; split hashes recorded | Present for fixture tasks |
| Rollout ID and Gateway event linkage | No new Gateway session; historical native rollout was already closed | Missing for the prepared set |
| Trainable model endpoint | No local generative model loaded; prior DeepSeek was an external API provider | Missing |
| Prompt and response token IDs | Not present in local historical DeepSeek usage evidence or synthetic fixture data | Missing; must be captured from the trainable model through the Gateway |
| Chosen-token log probabilities | Not present | Missing; cannot be inferred from text or billed token counts |
| Exact token-history continuity across tool turns | No per-turn local token history for these tasks | Missing |
| Rollout-level reward attached to model events | Synthetic reward exists only in the offline dataset | Native linkage missing |
| Trainer/optimizer/checkpoint | No Agent Lightning, VERL, vLLM, PyTorch or CUDA installed | Missing |
| Actual native update | Historical update count is zero; no new one executed | Not completed |
| Independent frozen post-training evaluation | Not applicable without a trained checkpoint | Not executed |

## Future VoyageMind integration outline

1. Keep the voyage task schema, tool allowlist, budget reservation, independent itinerary validator, and reward function fixed. Map each frozen synthetic task ID to Gateway rollout metadata without placing held-out labels in agent-visible state.
2. Replace only the model endpoint used by the agent with the Gateway's rollout-scoped `mode/train` URL for local training and `mode/val` URL for validation. The endpoint must serve the exact trainable local base model and tokenizer revision. Do not route a hosted DeepSeek API response into a pretend local checkpoint.
3. Let the real VoyageMind runtime execute its normal tools and control flow. Emit the validator-derived reward once per rollout and verify that each model turn generated Gateway events with token IDs and matching chosen-token log-probability lengths.
4. Check multi-turn history continuity with the pinned rollout adapter. A mismatch, missing event or reward must make the sample ineligible; do not fill or synthesize token/log-probability fields.
5. Use the frozen train/development/sealed-evaluation splits. Run a GPU allocation smoke, one real training step, checkpoint save/load, then one frozen evaluation. Keep telemetry local unless explicitly authorized.

This outline is a future design, not evidence that steps 1–5 have been executed. The prepared data and current CPU learning experiments do not alter the prior native-rollout status.
