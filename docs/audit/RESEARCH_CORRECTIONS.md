# Research integrity corrections

## TinyLM score and scope

The released Advanced Learning study reliably records 240 Adam steps on 1,795 parameters. The seed-derived initial hash, saved final weight hash and checkpoint file hash were reproduced from the archived inputs. The model uses one masked self-attention layer and a vocabulary projection. It has no feed-forward block or normalization layer.

The released result shows cross entropy of **3.764086 → 0.426845**. Its evaluator averages batch means equally. The last batch of two windows received the same weight as the first batch of 64. Recomputing with equal weight for each target token on the frozen initial and final weights gives **3.763485 → 0.488099**.

The sentence sets have no exact train/evaluation duplicates. Each of the **66 evaluation windows** has a matching 25-token sequence in the training windows, including the next-token target. No disjoint evaluation window remains under this rule. The corrected loss measures fit to this synthetic grammar. Performance on unseen windows is unmeasured. No new optimizer steps or samples were used for this correction.

The current implementation uses a per-token mean and reports window reuse for local replays. The original [published result and training index](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0) remain available. The [current index](../advanced-agent-learning/results/TRAINING_EXPERIMENT_INDEX.json) distinguishes the original executed code from the maintained code and records artifact hashes after the tokenizer metadata edit.

## Memory and prospective evaluation

For the Gate E V10 no-cue case, Structured and Hybrid recalled the saved preference. Lexical-only and Embedding-only had zero retrieval recall. The baseline task success flag was true for these two runs. The evaluator did not mark their saved activity preference as satisfied. Hybrid Full History retrieved the relevant record and still missed the saved activity preference.

The six live prospective cases evaluate the same six model proposals under Direct and candidate-constrained Hybrid. Each arm matched the task-level expected outcome 6/6. Hybrid's infeasible and insufficient-data rows have empty typed unknown-field lists and a default count of zero. The preserved metric lacks separate typed scoring for these four rows.
