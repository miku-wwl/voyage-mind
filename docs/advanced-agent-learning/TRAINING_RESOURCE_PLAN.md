# Advanced Training Resource Plan

## Current verified boundary

- Windows 11, 16 logical processors, 31.31 GiB visible RAM, 5.13 GiB available at preflight.
- WSL2 `devops-lab`: 12.66 GiB total and 5.99 GiB available at preflight; `/mnt/d` had 54 GiB free.
- Windows volumes: C: 28.17 GiB free; D: 54.03 GiB free.
- Display adapter: AMD Radeon 780M. `nvidia-smi` is absent; CUDA is unavailable.
- Existing isolated-from-project interpreter used without modification: Python 3.13.9, NumPy 2.5.5, OR-Tools 9.15.6755, ONNX Runtime 1.32.0. PyTorch, Transformers, PEFT, TRL, Agent Lightning, VERL, vLLM, and psutil were not installed.
- Existing Hugging Face cache contains a small speech recognition model, not a trainable generative language-model base. No model was downloaded for these experiments.

The available CPU and memory were sufficient for the 1.8K-parameter NumPy causal language model and tiny NumPy policies. The machine has no NVIDIA GPU, and the currently cached model is not an SFT/LoRA base.

## Experiment resource limits actually used

| Experiment | Parameters | Optimizer steps | Dataset | Compute |
|---|---:|---:|---|---|
| Logistic regression | 5 | 300 | 200 train / 56 test synthetic vectors | NumPy CPU |
| Neural action policy | 136 | 400 batch updates (50 epochs over 180 train tasks) | 180 train / 60 development / 80 sealed evaluation | NumPy CPU |
| Causal language model | 1,795 | 240 | 150 train / 33 development / 33 sealed evaluation synthetic sentences | NumPy CPU, one attention head, context 24; peak process working set 92,385,280 bytes; 0.442 seconds |

The LLM exercise is limited to random initialization, character tokens, a tiny hidden width, a short context, 240 fixed optimizer steps, and a compact checkpoint. No model-quality or travel-task claims are made from it.

## Why SFT/LoRA and native training were not started

There is no cached trainable generative base, PyTorch, Transformers, PEFT, TRL, Agent Lightning, VERL, or vLLM in the available Python environment. The pinned Agent Lightning v1.0.3 training path is a CUDA/VERL/vLLM stack and its local setup builds FlashAttention. Its CPU VERL dependency group is documented in the tagged `pyproject.toml` as a type-checking environment, explicitly not a training environment. The workstation has an AMD integrated GPU and no CUDA device. Installing the multi-gigabyte stack or fetching a base model would not create a credible CPU-only native-training path, and no such download or installation was authorized.

The setup guide and shell script in the v1.0.3 tag also disagree on the `vllm` version paired with VERL 0.8.0: the prose guide names 0.20.2 while the tagged setup script pins 0.22.0. This needs upstream-version clarification or a disposable compatibility smoke before any future run; this edition does not silently select or install one.

## Minimum future native-training campaign

1. Obtain explicit approval for a separate training campaign and a USD ceiling. Current additional GPU/AWS/Bedrock spend authorization is **USD 0**.
2. Resolve the tagged v1.0.3 VERL/vLLM discrepancy, then freeze the exact Agent Lightning commit, Python/CUDA/PyTorch/VERL/vLLM/FlashAttention versions and package hashes.
3. Select a trainable base model and tokenizer; review license, model revision and disk/RAM/VRAM requirements before download. Qwen2.5-0.5B-Instruct remains only a previously identified candidate, not a locally available or tested checkpoint.
4. Route local-model requests through the Agent Lightning Gateway training endpoint so the Gateway records prompt/response token IDs and chosen-token log probabilities. Keep the model, tokenizer, requests and training runtime local/private unless separately authorized.
5. Freeze the new synthetic task set, splits, independent validator, reward, allowed tools, rollout protocol and sealed evaluation before training. Require a training-eligible rollout, nonzero optimizer step, checkpoint hashes and independent evaluation before calling it training.
6. Start with one allocation smoke and one optimizer step. Stop on schema mismatch, no token/log-probability event, hard-constraint regression, OOM, telemetry leakage, unknown cost, or budget cap.
7. Capture exact before/after weight hashes, trainer logs, dataset/split hashes, step count, VRAM, runtime, checkpoint, evaluation and actual invoice/clearly labeled estimate. Stop and verify only campaign-owned resources were removed.

Do not use the prior DeepSeek API outputs as if they were local trainable model logits. Do not use the synthetic typed records in place of Gateway-captured token histories. No cloud instance, GPU, fine-tuning task, or new model request was created in this edition.
