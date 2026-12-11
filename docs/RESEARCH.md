# Research scope and findings

VoyageMind reports bounded engineering studies, not broad claims about agent quality. The full protocols, raw responses, failed runs, datasets, and historical checksums remain in the immutable v2.2.0 Git tree and the earlier research release. See [Archive](ARCHIVE.md) for recovery.

## Findings

- **Live strategy comparison:** a six-task pilot completed comparisons among Direct, Sequential, Supervisor, and Parallel strategies. In this sample Direct succeeded on 4/6; the other strategies succeeded on 6/6. Supervisor had the highest estimated cost. Parallel had a balanced result in this sample. The setup does not isolate agent count from tool and solver capability, and six tasks cannot establish a general ranking.
- **Prospective Direct/Hybrid comparison:** all six shared model proposals succeeded under both Direct and candidate-constrained Hybrid evaluation, with no hard-constraint violations. These were six common proposals evaluated twice, not twelve independent model tasks.
- **Reflection:** all eight natural-error tasks succeeded initially, so no natural error was available to repair. A natural-error repair rate is not estimable. Seeded-error results remain a separate study.
- **Memory and context:** structured and hybrid retrieval helped on the tested task; single-case results do not provide a general strategy ranking.
- **DSPy:** the bounded optimization pilot made 122 model requests. The baseline and candidate score were both 0.9201, so the selected prompt did not change and no gain was measured.
- **CPU policy learning:** in the synthetic LinUCB V3 environment, fixed Hybrid success was 92.50% and learned-policy success was 96.25%; hard violations changed from 7.50% to 3.75%. This is a descriptive result in a simulated task environment, not evidence of LLM policy generalization or weight updates.
- **Experience-guided execution:** mean reward fell from 0.728536 without experience to 0.699111 with guidance; the frozen LinUCB comparison was 0.752580. The observed guided result regressed.
- **Agent Lightning and model training:** one native live rollout was recorded, but it was not training-eligible and produced zero optimizer steps and zero LLM weight updates. GPU training was not run.
- **Independent review:** no independent human blind evaluation was completed.

The original full research scope remains PARTIAL_GO. Advanced training, GPU-scale weight updates, and independent blind review are later research. Their absence does not change the separately evaluated stable product scope.

## Evidence limits

The archived Product Manifest contains 269 assets; the Learning Manifest has 57 entries. The previous independent verification covered the full frozen scope. The legacy checksum set has 54 entries, 53 verified; the original historical bytes for research/results/v1.1.0/README.md remain unrecovered. The archive verifier does not replace or rewrite that limitation.

Study cost records are token-price estimates rather than provider transaction invoices. The prior DeepSeek total is historical; this repository cleanup makes no model calls, Bedrock requests, or new cloud resources.
