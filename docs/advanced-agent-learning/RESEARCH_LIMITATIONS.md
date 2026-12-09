# Research Limitations

- Labs A–H are deterministic fixtures. Their outputs explain orchestration, schemas, validation, and reward mechanics; they are not evidence of real-model behavior.
- Lab E uses explicitly seeded itinerary errors. It cannot estimate the incidence or repair rate of natural model errors.
- Lab F uses hand-authored numeric vectors. It does not evaluate an embedding model or semantic retrieval system.
- The Lab I–K task environment and rewards are synthetic. Train, development, and sealed-evaluation scenario hashes do not overlap, but the sealed split contains only 80 scenarios. Differences are descriptive and do not establish statistical or real-world generalization.
- The neural policy is supervised from the training split's synthetic reward oracle. It is not reinforcement learning and does not update VoyageMind or an LLM.
- Logistic regression is a five-parameter demonstration. It does not represent a travel agent policy.
- The 1,795-parameter TinyLM is randomly initialized and trained on 150 short synthetic grammar sentences. It learned next-character patterns on this tiny distribution; its sample greedy completion remains visibly malformed. The archived test has training-window overlap on 66/66 windows. The corrected per-token cross-entropy is 3.763485 to 0.488099. Generalization to unseen windows is unmeasured. See the [audit correction](../audit/RESEARCH_CORRECTIONS.md).
- No pretrained model was downloaded. No SFT, LoRA adapter training, full-model fine-tuning, or LLM reinforcement learning occurred.
- The prepared 56-row synthetic trajectory dataset has independent validation and actual reward labels but intentionally lacks Gateway-captured token IDs, chosen-token log probabilities, and trainable-model rollouts. Native Agent Lightning eligibility is false.
- The historical native rollout remains a rollout, not training: native optimizer steps and LLM weight updates remain zero.
- No independent human blind review was performed. No reviewer was supplied.
- No new paid model calls, cloud resources, Bedrock calls, GPU resources, or training-stack installs were made.
- The repository's two historical checksum mismatches remain preserved and are separate from the newly verified experiment dataset and checkpoint hashes.
