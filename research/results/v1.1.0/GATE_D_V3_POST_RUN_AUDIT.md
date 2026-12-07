# Gate D v3 post-run audit — seeded reflection repair

**Batch:** `voyagemind-v2.0-deepseek-gate-d-reflection-v3`  
**Study:** `reflection-repair-correction-v3`  
**Source commit:** `1507fb99e976ae8ffeb69f2a322445f20c1f4452`  
**Dataset SHA-256:** `17e2f219c83820e19691ff7a099b9191c8a3a6843b5704ba06d90f4f8e1b3234`  
**Raw result SHA-256:** `63b902de81307239f06ac5746d68f22e256d6ba31a1a06ac3d9f44c1d057197e`  
**CSV SHA-256:** `90abe7273d84ec2d53b46c8dfa405a3e166439e1a8863a8ffc2beb7ea33a9d8f`

## Outcome

The retest completed the two previously uncalled tasks, `reflection-date-order-03` and `reflection-excluded-city-04`. Both model-generated base candidates passed the independent evaluator before seeding. The registered mutation then replaced day 1 with `voyagemind-seed-unlisted-city-v3`, producing the expected `candidate_city_scope` and `valid_reference_cities` failures in both tasks.

Without reflection, both mutated candidates failed. One shared first revision repaired all three evaluator failure labels (`candidate_city_scope`, `valid_reference_cities`, and derived `task_success`) in both tasks, with no new hard-constraint violations. The one-round arm passed 2/2. The bounded-multiple arm also passed 2/2, but correctly stopped after the same successful first revision; it made no second-round call. Thus this pilot observed a seeded repair benefit over no reflection, but no additional benefit from a second round.

| Task | Base candidate | No reflection | One reflection | Multiple reflection | Model calls / estimated cost |
| --- | --- | --- | --- | --- | ---: |
| `reflection-date-order-03` | Valid | Seeded error remains | Repaired; 3 labels fixed | Stopped after successful round 1 | 2 / USD `0.001279` |
| `reflection-excluded-city-04` | Valid | Seeded error remains | Repaired; 3 labels fixed | Stopped after successful round 1 | 2 / USD `0.001427` |

The two synthetic tasks are too small to estimate natural error rates or support statistical claims. The known seeded city-scope defect does not test general reflection quality, itinerary feasibility against live routes, current prices, or availability. The prior v1 and v2 stopped batches remain separate; their exposed cases were not repeated.

## Usage and reconciliation

- Four DeepSeek API calls settled: two initial candidates and two first revisions. All four have provider request/response identifiers; retries: zero.
- Usage: 5,416 input tokens, 899 output tokens, USD `0.002706` estimated; USD `0` reserved and USD `0` unknown.
- Batch cap: USD `0.040000`; per-run cap: USD `0.013000`; Gate D phase cap: USD `0.120000`.
- PostgreSQL recorded 4 `ESTIMATED` attempts, the same token/cost totals, zero reserved/unknown cost, and four identified calls. Result/database reconciliation: `MATCHED`.
- The official read-only `https://api.deepseek.com/user/balance` preflight and postflight checks both returned available. The preflight minimum cushion was USD `0.080000`. Balance amounts were not persisted. No Workbench, top-up, or payment-setting change was used.
- Cumulative DeepSeek research estimate after this run: USD `0.200564`; remaining under the existing USD `1` authorization: USD `0.799436`. This is token-priced estimated usage, not a transaction-level billing statement.
- The previously documented historical ledger/database gap remains USD `0.034627`: prior ledger USD `0.197858` versus 147 prior PostgreSQL attempts totaling USD `0.163231`. The new v3 batch matches independently in both records and does not alter that gap.
- Gate D settled estimates across v1, v2, and v3 total USD `0.004719`; the USD `0.12` phase cap remains intact.

## Integrity and limits

The immutable v1 progress snapshot, v1 partial reconstruction, and v2 raw result remain preserved. Cases exposed in v1/v2 were excluded from this batch. The raw initial candidate, mutation, validator output, revision output, and all arm evaluations are retained in the JSON artifact. The CSV is a row-level export of that same run.

This is valid live-model evidence for a small, deliberately seeded reflection-repair pilot under synthetic local evaluation data. It is not a test of live travel information, reservation, or payment services, and it is not an independent held-out natural-error benchmark.
