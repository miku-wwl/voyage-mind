# Advanced Agent Learning — Feasibility and Gated Training Plan

**Status:** DEFERRED — no GPU training authorized or executed. No cloud resources, model downloads, Bedrock calls, or paid fine-tuning were started for this study edition.

## Current evidence and local capability check

- Existing VoyageMind native Agent Lightning live rollout: 14 native events, 3 tool events, 1 reward event; training eligible false; IS_TRAIN false; optimizer steps zero; LLM weight updates zero.
- The read-only preflight found no nvidia-smi on Windows PATH. A WSL2 GPU probe did not return before timeout and was stopped; local GPU/CUDA availability therefore remains unconfirmed. Agent Lightning was not reported by the application environment package query.
- The prior rollout integration result is not evidence VERL training can run on this Windows/WSL host.

## Compatible software baseline

Pin to **microsoft/agent-lightning v1.0.3**, not an unpinned main branch. Its tagged pyproject declares Python >=3.12. Its installation guide describes a single-node CUDA setup, with CUDA 12.9 or 13.0; VERL 0.7.1 or 0.8.0; the tagged setup script pairs those with vLLM 0.12.0 or 0.22.0 and builds FlashAttention 2.8.3. The official setup may take 10–30 minutes to build that extension before model loading and training. The full GPU stack is not installed here.

Official sources:
- [Agent Lightning v1.0.3 installation guide](https://github.com/microsoft/agent-lightning/blob/v1.0.3/docs/00-installation.md)
- [v1.0.3 pyproject and Python requirement](https://github.com/microsoft/agent-lightning/blob/v1.0.3/pyproject.toml)
- [v1.0.3 pinned VERL/vLLM/CUDA setup script](https://github.com/microsoft/agent-lightning/blob/v1.0.3/scripts/setup_verl.sh)

**Version qualification required:** The tagged installation script is an upstream compatibility baseline. VoyageMind has not completed a v1.0.3 + VERL + vLLM + VoyageMind trajectory/optimizer smoke test. Pin exact package hashes and validate one training step in a disposable environment before any study run. Do not reuse the application venv.

## Base model candidate and license

Candidate for the smallest technical smoke: **Qwen/Qwen2.5-0.5B-Instruct**, 0.49B parameters. Its model card declares Apache-2.0. That is a candidate, not a model already tested with VoyageMind or a proven Agent Lightning recipe. Before use, archive the exact model revision, tokenizer hash, model license and notice; review the complete license and dataset rights.

- [Qwen2.5-0.5B-Instruct model card and declared license](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)

Do not use DeepSeek API outputs or a proprietary provider model as the trainable checkpoint. Never download weights until the user separately approves a training campaign and the exact disk/GPU requirements are known.

## Smallest credible research design

1. **Freeze the application harness** at source SHA 78c1bb2f0093e4fb74411adb1cee2bfa43552d10. Keep tool permissions, system prompt, candidate schema, optimizer, validator and budget controls fixed across before/after evaluation.
2. **Prepare trajectories offline** from newly authored synthetic tasks with no personal data or third-party travel feed. Preserve state/action/tool inputs/observations, final candidate, validator result, split ID, environment hash and reward explanation. Do not include hidden reasoning. Deduplicate by normalized task and scenario hash.
3. **Split before training:** a small training set, a development set for stopping/model choice, and a sealed test set never used for reward tuning or checkpoint selection. Save dataset manifest and hashes before launching the trainer.
4. **Reward:** correctness first; hard-constraint violations receive a dominant negative term or invalidate the sample; correct infeasibility and explicit unknown preservation get separate labels; then optimize soft quality. The reward function must not reward a plausible itinerary that violates budget or driving constraints. Review for reward hacking with adversarial cases.
5. **Trainer:** use the Agent Lightning v1.0.3 integration with its pinned VERL backend only after the one-step compatibility smoke. Start with one small model, one GPU, batch/group size 1–4 and short context/generation limits; record optimizer step count, actual loss/reward, peak VRAM, wall time, errors, and checkpoint hashes. These are proposed constraints, not validated successful settings.
6. **Before/after evaluation:** same frozen harness and sealed items, baseline and candidate, per-task outcomes, hard violations, infeasible/unknown metrics, latency and resource cost. Do not select on sealed test. Require a nonzero optimizer step, a real checkpoint file, distinct before/after weight SHA-256 and an independent evaluator before saying “trained.”
7. **Checkpointing:** record base model revision and SHA manifest, tokenizer, config, optimizer state, trainer commit, dataset/split hashes, exact command, seed, logs and resulting checkpoint SHA-256. Store privately until license/security review.
8. **Logging/privacy:** the official Agent Lightning install guide notes Weights & Biases uploads logs/trajectories by default. For a future run, explicitly select an authorized local/offline logger or obtain approval for external telemetry, then verify no prompts, secrets, user data or held-out labels leave the machine.

## Compute and cost estimate

- **Existing environment:** no CUDA GPU was confirmed in this read-only preflight. CPU-only execution can test data contracts but cannot satisfy native GPU LLM weight training. Estimated incremental model/API spend for this deferred preparation: USD 0.00.
- **Future one-GPU smoke target:** a single NVIDIA L4-class GPU with at least 22 GiB usable device memory is a candidate target for a 0.49B-parameter short-context pilot, not a verified minimum. AWS documents g6.xlarge as an L4 instance with 22 GiB device memory. VERL rollout and trainer placement can need more memory than parameter size alone, so perform an allocation-only compatibility check and reduce batch/context or stop if it does not fit.
- **Cost method:** a two-hour cap would cost 2 × the selected region's current hourly GPU-instance rate, plus boot disk, storage duration, data transfer and tax. No AWS region or GPU rate was selected, so no numeric USD quote is claimed. Current AWS documentation points users to a regional price list/calculator for the current price. Any future run requires a refreshed region-specific estimate and a separately authorized USD ceiling; the historical AWS USD 5 operational limit does not authorize training. Current new AWS/GPU spend authorization: **USD 0.00**.

## Stop and cleanup gates

Before starting, require a separately approved campaign and cost ceiling; a chosen legal model/checkpoint; model/data license review; a sealed dataset manifest; verified no external telemetry; CUDA/VERL/vLLM/torch compatibility; free disk/GPU capacity; explicit stopping rules.

Stop immediately on: schema/contract mismatch; no training-eligible trajectory; reward/validator disagreement; any hard-constraint regression beyond the preregistered threshold; GPU OOM; unknown cost; external data upload; missing checkpoint/hash; budget cap reached.

At completion, terminate the one authorized runtime, verify no instance remains, remove only the campaign's permitted storage/volume, preserve the sanitized run manifest, and perform an independent before/after evaluation.

## Success declaration checklist

A future report may mark training completed only when it contains:
- actual training trajectories and reward values;
- optimizer steps greater than zero and a trainer log;
- before and after checkpoint hashes that differ;
- exact model, tokenizer, code and environment revisions;
- independent frozen evaluation against the same harness;
- hard-constraint, infeasible and unknown-preservation results;
- actual resource duration and provider invoice or clearly labeled estimate;
- cleanup evidence and unresolved limitations.

Until then: **NATIVE_AGENT_LIGHTNING_OPTIMIZATION = DEFERRED; LLM_WEIGHT_TRAINING = NOT_EXECUTED.**