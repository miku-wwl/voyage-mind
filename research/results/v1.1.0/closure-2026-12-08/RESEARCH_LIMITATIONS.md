# Research limitations — 2026-12-08

- Historical live-model estimates are token-price calculations, not transaction-level DeepSeek invoices. The DeepSeek balance endpoint did not expose automatic top-up settings.
- The closure made no DeepSeek completion request because the read-only balance check did not meet the preregistered 2x cost cushion. The registered Gate E cases are exhausted; no exposed case was replayed.
- Gate B/C/D/E results are small synthetic or seeded pilots with previously visible tasks. They do not establish statistical generalization or real customer performance.
- The new three-seed policy study used public synthetic TRAIN and DEVELOPMENT splits. Every development router selected the deterministic baseline; no improvement was observed. No blind or held-out data was loaded.
- Agent Lightning demonstrated local rollout/event integration only. There was no model-generated training trajectory, optimizer, GPU, or weight update.
- DSPy/GEPA prompt optimization was not executed.
- Free public geocoding/routing/weather were tested in a prior one-request-per-service smoke. Current full-trip integration and provider reliability remain untested.
- There is no paid travel inventory integration, booking, or payment flow.
- Local dependency audits were clean; the final CI images passed the configured Trivy `HIGH,CRITICAL` gates. Docker Hub publishing rights remain unverified, so no image was pushed.
- AWS final billing is pending for the historical USD 0.011583 unknown usage estimate.

These gaps are why this closure is `PARTIAL_GO` and does not release v2.0.0.
