# VoyageMind Advanced Agent Learning

This standalone supplement teaches how an agent loop, tool boundary, solver, reward, policy update, and language-model weight update work beneath a framework. It adds runnable exercises to the existing [24-chapter Masterclass](../ai-agent-engineering-masterclass/README.md); it does not replace or rebuild it.

## Run it

Use Python 3.12 or later. The validated environment used Python 3.13.9, NumPy 2.5.5, and OR-Tools 9.15.6755 from the existing VoyageMind application virtual environment. No dependency was installed or upgraded during the study. A clean environment can install the two pinned packages from `requirements.txt` in a dedicated learning virtual environment.

From this directory:

```powershell
python run_experiments.py
python -m unittest discover -s tests -p "test_*.py" -v
python run_experiments.py --index-only
```

`run_experiments.py` uses only local synthetic inputs. It sends no model requests and creates no cloud resources. It writes generated inputs to `data/`, results and compact checkpoints to `results/`.

## Lab map

| Lab | Mechanism | Implementation |
|---|---|---|
| A | State → model → action → tool → observation → termination, with limits and error states | `src/learning_labs.py` |
| B | Small JSON-schema subset, typed arguments, tool registry, malformed and oversized responses | `src/learning_labs.py` |
| C | Observation-driven ReAct and precomputed Plan-and-Execute | `src/learning_labs.py` |
| D | Direct candidate, independent validator, and OR-Tools CP-SAT | `src/learning_labs.py` |
| E | Seeded invalid itinerary, no repair, deterministic repair, fixture repair | `src/learning_labs.py` |
| F | Structured and lexical memory, hand-authored numeric similarity vectors, expiry, current-request precedence | `src/learning_labs.py` |
| G | Sequential, parallel and supervisor-style workers, failures, result conflict, shared budget | `src/learning_labs.py` |
| H | Reward components and a cost-only reward-hacking counterexample | `src/learning_labs.py` |
| I | Disjoint-arm LinUCB with observed training rewards and a held-out evaluation split | `src/policy_learning.py` |
| J | Logistic regression with explicit forward pass, cross-entropy gradient, and parameter updates | `src/policy_learning.py` |
| K | Small neural action policy compared by task reward, safety, cost and tool calls | `src/policy_learning.py` |
| L | Random-initialized character-level causal attention LM, manual backpropagation and next-token loss | `src/tiny_lm.py` |

Synthetic offline Agent Lightning contract records are created by `src/prepare_training_data.py`. They contain states, allowed tools, visible observations, actions, candidates, independent validation, rewards, split labels and scenario hashes. They deliberately do not contain fake token IDs, log probabilities, hidden reasoning, or a claim of native training eligibility.

## What the experiments mean

- Labs A–H are deterministic software mechanisms, not model-behavior evidence.
- Lab E injects an error on purpose; it does not estimate the rate of natural model errors.
- Lab F's vectors are manually authored teaching numbers, not embeddings from an embedding model.
- Lab I is a small contextual bandit. Lab K is supervised distillation from a synthetic reward oracle. Neither updates LLM weights.
- Lab L does update every listed language-model parameter using Adam and next-character cross-entropy. It is a randomly initialized technical exercise, not pretraining a capable language model, fine-tuning a pretrained model, LoRA, RL, or Agent Lightning training.
- Test scores are descriptive for these generated fixtures; they do not show generalization to real trips or users.

## Related VoyageMind source

The production concepts are implemented in the existing product paths: `backend/app/agent/runtime.py`, `state.py`, `provider.py`, `plan_schemas.py`, `strategies.py`, `multi_agent.py`, `budget.py`, `usage_ledger.py`, `backend/app/memory/context.py`, `backend/app/learning/agent_lightning.py`, and `backend/app/evaluation/`. These labs are independent teaching implementations and do not enter the application's runtime path.

## Outputs and provenance

- `data/policy_splits.json` — seeded train/development/sealed-evaluation scenarios and split hashes.
- `data/tiny_lm_text_splits.json` — fully synthetic text splits and hashes.
- `data/agent_lightning_synthetic_trajectories.json` — offline typed trajectory examples, independently validated and explicitly ineligible for native LM training.
- `results/EXPERIMENT_RESULTS.json` — combined actual execution record with source file hashes, dependency versions, training metrics and checkpoint hashes.
- `results/TRAINING_EXPERIMENT_INDEX.json` — source/data/checkpoint SHA-256 index; `--index-only` regenerates it without running model updates.
- `results/POLICY_TRAINING_RESULTS.json` — policy and logistic-regression metrics and checkpoint digests.
- `results/TINY_LM_RESULTS.json` and `results/tiny_causal_lm.npz` — actual random initialization, weight hashes, optimizer steps, loss measurements, causal-mask probe and model checkpoint.
- `results/linucb_state.npz`, `results/logistic_regression.npz`, `results/neural_policy.npz` — small educational parameter checkpoints.
- `ENVIRONMENT_PREFLIGHT.json`, `AGENT_LIGHTNING_TRAINING_AUDIT.json`, and `AGENT_LIGHTNING_TRAINING_CONTRACT.md` — measured resource boundary and pinned native-training contract audit.

Rebuild these outputs with `python run_experiments.py`. The archived results are the specific run used for this edition; rebuilding produces new runtime and checkpoint hashes.
