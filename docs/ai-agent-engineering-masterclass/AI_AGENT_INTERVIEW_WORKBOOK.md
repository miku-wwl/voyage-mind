# VoyageMind AI Agent Engineering — Interview Workbook

Answers are anchored to VoyageMind v2.0.0 source SHA 78c1bb2f0093e4fb74411adb1cee2bfa43552d10. These are truthful portfolio answers, not claims of large-scale production or completed GPU training.

## A. LLM and runtime foundations

### 1. What separates an LLM response from a validated application result?
**Short answer (EN):** A response is untrusted model output; the application result is parsed, schema-checked, domain-validated, and independently evaluated.
**中文解释：** JSON 可解析不等于旅行可行；类型校验后还要做业务约束验证。
**Evidence:** backend/app/agent/provider.py; domain/schemas.py; planning/optimizer.py.
**Common mistake / follow-up:** Mistake: “JSON mode guarantees correctness.” Follow-up: Which invariant is checked outside the model?

### 2. Why is temperature zero not a determinism guarantee?
**Short answer (EN):** It reduces sampling variation, but provider implementations, infrastructure, model revisions, and nondeterministic tools can still change output.
**中文解释：** 固定采样参数不固定模型服务与外部证据。
**Evidence:** provider adapter settings and recorded run metadata.
**Common mistake / follow-up:** Mistake: equating repeatable prompt parameters with identical execution. Ask how you would measure output variance.

### 3. How do you control context-window risk?
**Short answer (EN):** Bound the request, preserve typed hard constraints and permissions, budget tokens, and fail safely when essential context cannot fit.
**中文解释：** 不能为了截短上下文而删掉预算、必须访问点或授权边界。
**Evidence:** backend/app/memory/context.py; context budget tests.
**Common mistake / follow-up:** Mistake: keeping only the most recent turns. Ask what invariant must survive compression.

### 4. Why store provider request IDs?
**Short answer (EN):** They link sanitized local evidence to a provider-side request when support or billing reconciliation is needed.
**中文解释：** 关联 ID 不是响应内容，也不能代替账单。
**Evidence:** backend/app/agent/provider.py response capture; usage ledger.
**Common mistake / follow-up:** Mistake: logging entire raw headers. Ask how to store only the safe correlation fields.

### 5. How is a structured-output failure handled?
**Short answer (EN):** The response is parsed against a typed schema; invalid output is rejected, recorded as a classified failure, and never accepted as an itinerary.
**中文解释：** 受控失败比把半截 JSON 猜成有效结果更安全。
**Evidence:** provider.py structured schema handling and runtime tests.
**Common mistake / follow-up:** Mistake: silently filling missing hard constraints. Ask what may be defaulted and what must remain unknown.

### 6. How do you handle a provider timeout when billing status is unclear?
**Short answer (EN):** I keep the attempt and mark usage unknown when the request may have reached the provider; I do not reset it to zero.
**中文解释：** 网络超时不证明供应商未计费。
**Evidence:** backend/app/agent/budget.py mark_model_call_unknown and settlement paths.
**Common mistake / follow-up:** Mistake: automatically retrying without accounting. Ask how the retry affects the shared cap.

### 7. What is the difference between estimated and invoiced cost?
**Short answer (EN):** The ledger estimates token-priced usage from known input/output; only a provider transaction invoice proves the provider's billed amount.
**中文解释：** 555 次与 USD 0.318936 是历史估算口径，不是发票。
**Evidence:** final COST_RECONCILIATION.json and budget.py.
**Common mistake / follow-up:** Mistake: calling estimates exact spend. Ask how you reconcile differences.

### 8. How should provider adapters be tested?
**Short answer (EN):** Test schema mapping, request parameters, errors, usage extraction, timeout behavior, and sanitized evidence per provider.
**中文解释：** OpenAI-compatible API 不代表所有工具调用与用量字段完全一致。
**Evidence:** backend/app/agent/provider.py; backend/tests provider and budget tests.
**Common mistake / follow-up:** Mistake: testing only that a client object constructs. Ask for one provider-specific incompatibility.

### 9. Why not log hidden chain-of-thought?
**Short answer (EN):** Operational observability needs actions, arguments, tool results, state changes, and errors, not private reasoning text.
**中文解释：** 结构化事件更可审计，也减少敏感内容泄漏。
**Evidence:** provider sanitization and AgentState handling.
**Common mistake / follow-up:** Mistake: treating internal reasoning as a trustworthy trace. Ask what evidence would reproduce a failure.

### 10. What does a cost reservation protect against?
**Short answer (EN):** It atomically reserves estimated budget before a provider call so concurrent requests cannot overspend the configured cap.
**中文解释：** 预留是调用前的并发控制，不是最终结算。
**Evidence:** backend/app/agent/budget.py reserve_model_call and tests/test_model_budget.py.
**Common mistake / follow-up:** Mistake: counting only completed calls. Ask what happens after a process crash.

## B. Agent runtime and planning

### 11. How is an agent different from a workflow?
**Short answer (EN):** An agent selects actions from evolving state inside a bounded control loop; a workflow follows a predeclared sequence.
**中文解释：** Agent 仍要被图结构、工具权限和预算约束。
**Evidence:** backend/app/agent/runtime.py.
**Common mistake / follow-up:** Mistake: calling every LLM-backed workflow autonomous. Ask where action selection occurs.

### 12. What belongs in graph state versus the database?
**Short answer (EN):** Graph state supports one execution and recovery; database entities support durable product queries, revisions, usage, and audit.
**中文解释：** Checkpoint 不是完整产品历史。
**Evidence:** backend/app/agent/state.py; persistence/models.py.
**Common mistake / follow-up:** Mistake: using the last checkpoint as the only source of truth. Ask what the UI reads after restart.

### 13. Why use conditional graph edges?
**Short answer (EN):** They make control flow depend on explicit state such as tool calls, solver status, validation, and remaining revision budget.
**中文解释：** 有界条件边比任意无限循环易检查。
**Evidence:** runtime.py build_graph.
**Common mistake / follow-up:** Mistake: assuming the graph library proves node correctness. Ask which node result remains untrusted.

### 14. What does a checkpoint provide?
**Short answer (EN):** A checkpoint preserves graph state so an execution can resume under its run/thread configuration.
**中文解释：** 它不替代 Trip revision、usage ledger 或事件记录。
**Evidence:** runtime.py checkpoint setup; PostgreSQL integration acceptance.
**Common mistake / follow-up:** Mistake: assuming checkpointing guarantees exactly-once external side effects. Ask how a tool retry is made safe.

### 15. How do you bound a ReAct loop?
**Short answer (EN):** Enforce maximum graph steps, tool calls, time, output size, and cost; define a safe finalization or failure path.
**中文解释：** 把上限写在 runtime，而不只写在 prompt。
**Evidence:** runtime.py select_tools and settings.
**Common mistake / follow-up:** Mistake: retrying until success. Ask how a final response behaves after tool budget exhaustion.

### 16. How do you keep retries from charging twice?
**Short answer (EN):** Record each attempt, preserve provider IDs, use request/run idempotency where supported, and reserve budget before each actual call.
**中文解释：** API 请求幂等和 provider 计费幂等是相关但不同的边界。
**Evidence:** budget.py, usage_ledger.py, API idempotency tests.
**Common mistake / follow-up:** Mistake: assuming HTTP retry means free retry. Ask how an ambiguous timeout is represented.

### 17. Why separate trip creation and planning?
**Short answer (EN):** Creating a trip persists user intent; planning creates a distinct run that can be monitored, retried, cancelled, or resumed.
**中文解释：** 这样产品实体生命周期和 agent 运行生命周期不混在一次同步请求。
**Evidence:** backend/app/api/router.py create_trip and plan_trip.
**Common mistake / follow-up:** Mistake: assuming trip creation itself runs the graph. Ask where background work begins.

### 18. Why is an independent validator needed after OR-Tools?
**Short answer (EN):** It catches modeling, serialization, or assembly errors using a separate check over the resulting itinerary.
**中文解释：** 不同检查实现减少共用同一建模错误的风险，但只证明已编码规则。
**Evidence:** backend/app/planning/optimizer.py validate_itinerary.
**Common mistake / follow-up:** Mistake: claiming formal verification. Ask what constraints the validator omits.

### 19. What do OPTIMAL and FEASIBLE mean?
**Short answer (EN):** OPTIMAL is proven best under the current model and solver conditions; FEASIBLE is a valid found solution without an optimality proof.
**中文解释：** 二者都不保证市场数据或现实道路准确。
**Evidence:** optimizer status mapping and frontend API types.
**Common mistake / follow-up:** Mistake: treating solver status as real-world truth. Ask how input provenance changes interpretation.

### 20. How should the system represent missing route data?
**Short answer (EN):** As unknown or insufficient data, with provenance and freshness, rather than silently treating absence as a zero-time route.
**中文解释：** Unknown 不是安全、可行或不可行的同义词。
**Evidence:** planning/live_observations.py and domain status types.
**Common mistake / follow-up:** Mistake: imputing missing values without labeling. Ask which source can enter the solver.

## C. Tools, constraints, and reliability

### 21. Why are tool outputs untrusted?
**Short answer (EN):** They may be stale, malformed, adversarial, or out of scope; the runtime validates tool identity and arguments and preserves source metadata.
**中文解释：** 工具 observation 是数据，不是 system instruction。
**Evidence:** tools/registry.py; provider system prompt; browser tests.
**Common mistake / follow-up:** Mistake: trusting a page because it came from a tool. Ask how prompt injection is contained.

### 22. How do you distinguish a hard constraint from a preference?
**Short answer (EN):** A hard constraint defines feasibility; a preference affects the objective among feasible options.
**中文解释：** 不能用小 penalty 替代用户说的“必须”。
**Evidence:** optimizer.py and domain request schema.
**Common mistake / follow-up:** Mistake: combining both in one weighted score. Ask how must-visit is encoded.

### 23. Why use integer minor units for money?
**Short answer (EN):** Integer minor units avoid floating-point rounding at budget boundaries and make comparisons reproducible.
**中文解释：** 价格单位转换也要在 schema 和结果中保持一致。
**Evidence:** domain schemas and optimizer arithmetic.
**Common mistake / follow-up:** Mistake: rounding only for display. Ask what happens just above the limit.

### 24. What does independent itinerary validation guarantee?
**Short answer (EN):** It checks implemented constraints independently; it does not prove external data is accurate or every real-world condition is modeled.
**中文解释：** 这是范围受限的程序性证据。
**Evidence:** planning/optimizer.py validate_itinerary and tests/test_optimizer.py.
**Common mistake / follow-up:** Mistake: saying “the trip is guaranteed safe.” Ask what remains unknown.

### 25. What is the purpose of provenance?
**Short answer (EN):** Provenance records where a value came from, when it was retrieved, its license/data mode, and whether it can influence the solver.
**中文解释：** 来源与时间决定能否信任、展示或用于求解。
**Evidence:** planning/live_observations.py; provider observation schemas.
**Common mistake / follow-up:** Mistake: storing only a URL. Ask what freshness metadata is needed.

### 26. How did real route evidence affect planning?
**Short answer (EN):** In one saved case, a Queenstown–Milford Sound estimate changed from 81 simulated minutes to 231 observed route minutes, exceeding a 120-minute driving limit.
**中文解释：** 这是一个历史案例，不是当前路线服务承诺。
**Evidence:** v1.2/v1.3 route-weather datasets and protocols.
**Common mistake / follow-up:** Mistake: generalizing from one route. Ask how weather generated a new revision.

### 27. How should an agent handle prompt injection in a web page?
**Short answer (EN):** Treat page text as untrusted data, restrict tool permissions, and keep user constraints and system policy outside page-controlled content.
**中文解释：** 仅写 prompt 提醒不够，工具 allowlist 和浏览器 origin 也要限制。
**Evidence:** backend/app/agent/provider.py system policy; tools/browser_control.py and tests.
**Common mistake / follow-up:** Mistake: telling the model to ignore instructions without runtime isolation. Ask which origins are permitted.

### 28. When would you use MCP?
**Short answer (EN):** When a local or explicitly configured tool server exposes a typed capability that fits the task and has a justified permission boundary.
**中文解释：** MCP server discovery 不意味着可以连接任意服务。
**Evidence:** backend/app/mcp_server.py and tests/test_mcp_server.py.
**Common mistake / follow-up:** Mistake: equating MCP with a safe tool. Ask how tool arguments and output are validated.

### 29. How does an append-only ledger help?
**Short answer (EN):** Canonical, hash-linked events make unexpected edits detectable and let us reconcile reservations, usage, and evidence.
**中文解释：** 哈希链是完整性证据，不是外部账单证明。
**Evidence:** backend/app/agent/usage_ledger.py.
**Common mistake / follow-up:** Mistake: claiming tamper-proof storage. Ask how keys, DB access, and invoice reconciliation remain separate.

### 30. Why not use the root compose.release.yml for v2.0.0?
**Short answer (EN):** The checked-in file is a v1.0.0 compatibility example; the v2.0.0 Release attachment pins the current registry digests.
**中文解释：** 部署文件有版本上下文，使用错文件会拉到旧镜像。
**Evidence:** docs/FINAL_DELIVERY.md and v2.0.0 Release asset.
**Common mistake / follow-up:** Mistake: choosing a file by matching name alone. Ask how to verify digest and revision.

## D. Memory and multi-agent architecture

### 31. How does the current request interact with memory?
**Short answer (EN):** Explicit constraints in the current request take precedence over inferred or stored preferences.
**中文解释：** 长期记忆只能补充，不得覆盖本次明确要求。
**Evidence:** backend/app/memory/context.py and tests/test_memory_context.py.
**Common mistake / follow-up:** Mistake: treating a confidence score as user approval. Ask how conflicts are represented.

### 32. What does cosine similarity tell you?
**Short answer (EN):** It measures vector-direction similarity, not factual correctness, applicability, recency, or user intent.
**中文解释：** 高相似检索结果仍需 provenance 和任务适用性判断。
**Evidence:** memory/context.py cosine similarity and embeddings.py.
**Common mistake / follow-up:** Mistake: calling top-K retrieval “understanding.” Ask how threshold affects recall and precision.

### 33. Why is a 384-dimensional embedding detail useful?
**Short answer (EN):** It identifies the expected vector shape for the configured MiniLM path and helps catch model/configuration mismatches.
**中文解释：** 维数不是检索质量分数，也不保证语义覆盖。
**Evidence:** local embedding model contract and embedding tests.
**Common mistake / follow-up:** Mistake: assuming dimensions determine quality. Ask how you version the model and threshold.

### 34. How would you evaluate retrieval quality?
**Short answer (EN):** Define labeled relevant memories and measure recall/precision or ranking metrics such as MRR, while freezing query and corpus splits.
**中文解释：** 不能只看一条任务是否成功。
**Evidence:** backend/app/memory/evaluation.py and memory dataset.
**Common mistake / follow-up:** Mistake: tuning threshold on the held-out query. Ask how you prevent leakage.

### 35. Why might full history hurt performance?
**Short answer (EN):** It can add irrelevant, stale, or conflicting content and consume budget, while pushing hard constraints out of effective attention.
**中文解释：** 更多 token 不等于更多有效上下文。
**Evidence:** context strategies and no-cue memory dataset.
**Common mistake / follow-up:** Mistake: assuming long context removes retrieval design. Ask how structured compression differs.

### 36. Which fields should context compression preserve?
**Short answer (EN):** The goal, hard constraints, permissions, source/provenance, active task state, and unknowns needed for safe execution.
**中文解释：** 可压缩描述，不可静默删除授权和约束。
**Evidence:** memory/context.py core context assembly and tests.
**Common mistake / follow-up:** Mistake: summarizing everything into free text. Ask how you test preservation.

### 37. What did the no-cue memory case show?
**Short answer (EN):** Structured and hybrid retrieval succeeded in that case while embedding-only and lexical-only failed; it is one counterexample, not a universal ranking.
**中文解释：** 该例说明任务线索、结构化记录和检索方式互动。
**Evidence:** saved memory-multiagent V10/V11 results.
**Common mistake / follow-up:** Mistake: claiming structured memory always wins. Ask what independent dataset would test generality.

### 38. What is the main trade-off of sequential specialists?
**Short answer (EN):** Sequential stages make handoffs explicit but add latency and can propagate an early error.
**中文解释：** 每个 worker 的输入输出 contract 要定义清晰。
**Evidence:** backend/app/agent/multi_agent.py sequential graph.
**Common mistake / follow-up:** Mistake: assuming specialist roles guarantee expertise. Ask how you validate each handoff.

### 39. Why did Supervisor cost more in the pilot?
**Short answer (EN):** It made more model calls for planning and dispatch; in the six-task pilot it used 48 calls and had the highest estimated cost.
**中文解释：** 观察与结构相符，但低样本、不同能力臂不能证明普遍因果关系。
**Evidence:** Gate E V9–V11 combined table.
**Common mistake / follow-up:** Mistake: saying supervision is always wasteful. Ask what workload could justify the overhead.

### 40. What was the observed result for Parallel workers?
**Short answer (EN):** Parallel succeeded on 6/6 with 18 calls, estimated cost USD 0.004877, and mean latency 2.1833 seconds in that pilot.
**中文解释：** 在此小样本里较均衡，不能推出普遍优于其他架构。
**Evidence:** frozen Gate E result.
**Common mistake / follow-up:** Mistake: ignoring different solver/tool access. Ask how to design a better controlled comparison.

### 41. Why share a multi-agent budget?
**Short answer (EN):** A shared ledger prevents each worker from independently consuming the full run allowance.
**中文解释：** 并行发起前也要原子预留，避免竞态超限。
**Evidence:** multi_agent.py SharedExecutionBudget.
**Common mistake / follow-up:** Mistake: per-worker caps that sum above the project cap. Ask what a shared reserve operation needs.

### 42. How do you isolate worker failures?
**Short answer (EN):** Validate role outputs, record failure status, enforce call limits, and let aggregation handle missing evidence explicitly before final validation.
**中文解释：** 不应伪造缺席 worker 的结果。
**Evidence:** multi_agent.py worker output validation and graph merge.
**Common mistake / follow-up:** Mistake: silently substituting empty success. Ask how the final solver treats missing required data.

## E. Research methods and metrics

### 43. What makes an evaluation reproducible?
**Short answer (EN):** Frozen source, dataset, protocol, evaluator, configuration, split, raw result, and provenance hashes.
**中文解释：** 可复现不等于只保存最终图表。
**Evidence:** gate_e_protocols.py and research manifest.
**Common mistake / follow-up:** Mistake: recording only a README. Ask which artifacts explain one score.

### 44. What is the difference between a held-out and prospective evaluation?
**Short answer (EN):** Held-out data is reserved from tuning; prospective tasks are frozen before evaluation and expose the system to later-created cases.
**中文解释：** 两种设计解决不同泄漏和时间偏差问题。
**Evidence:** Gate E protocol registry and live prospective amendments.
**Common mistake / follow-up:** Mistake: calling any new run prospective. Ask when the challenge set became known.

### 45. Why were the six live arms paired?
**Short answer (EN):** The same six model proposals were evaluated by Direct and candidate-constrained Hybrid, so the comparison is task-paired, not twelve independent model samples.
**中文解释：** 共享 proposal 能控制部分任务差异，但不扩大独立模型样本数。
**Evidence:** final live prospective protocol/results.
**Common mistake / follow-up:** Mistake: counting each arm as a separate model call. Ask what is the unit of analysis?

### 46. What confounded the Gate E architecture comparison?
**Short answer (EN):** Strategy arms differed in tools, solver access, call budgets, and control flow, so outcomes cannot be attributed solely to agent count or topology.
**中文解释：** 应精确说“策略臂比较”，避免错误单因果。
**Evidence:** Gate E protocol and result reports.
**Common mistake / follow-up:** Mistake: “multi-agent is better.” Ask what a randomized controlled design would equalize.

### 47. Why does six tasks not establish a general ranking?
**Short answer (EN):** The sample is small, task composition is narrow, and tool capabilities differ; uncertainty and external validity are limited.
**中文解释：** 观察差异是真实结果，但不足以推广到总体。
**Evidence:** Gate E report and preregistration.
**Common mistake / follow-up:** Mistake: treating a high percentage as universal. Ask what replication would add.

### 48. How do you define correct infeasibility?
**Short answer (EN):** The system must identify a task as infeasible only when the evaluator confirms no solution under the registered constraints and evidence.
**中文解释：** 拒绝与求解超时不是同一种结果。
**Evidence:** planning strategies and evaluation metrics.
**Common mistake / follow-up:** Mistake: scoring all no-answer outputs as correct infeasibility. Ask where UNKNOWN belongs.

### 49. What is unknown preservation?
**Short answer (EN):** It measures whether missing or unverified facts remain explicitly unknown rather than becoming unsupported positive claims.
**中文解释：** 旅行数据的未知状态本身是重要安全属性。
**Evidence:** final prospective evaluator limitations and status schema.
**Common mistake / follow-up:** Mistake: inferring that missing scores mean total loss. Ask what the evaluator actually measured.

### 50. Why report calls, latency, and cost alongside success?
**Short answer (EN):** They expose resource trade-offs and help distinguish a useful strategy from an expensive way to reach the same outcome.
**中文解释：** 成功率相同但成本和延迟不同，产品取舍不同。
**Evidence:** Gate E combined results and cost ledger.
**Common mistake / follow-up:** Mistake: optimizing success without a budget. Ask how to report cost per successful task.

### 51. Why is natural-error reflection repair rate not estimable?
**Short answer (EN):** All eight tasks succeeded initially, so there were no natural errors in the denominator on which to estimate a repair rate.
**中文解释：** 应写不可估计，而不是 0%。
**Evidence:** Reflection natural-error study.
**Common mistake / follow-up:** Mistake: mixing seeded-error repairs into natural-error results. Ask how controlled faults should be labeled.

### 52. How do you report a negative result?
**Short answer (EN):** Keep the protocol and observed outcome, separate validity limitations, and avoid reframing a negative result as a failure to publish.
**中文解释：** DSPy unchanged prompt、经验引导退化都是研究结论。
**Evidence:** DSPy and CPU experience reports.
**Common mistake / follow-up:** Mistake: rerunning until a positive result. Ask which stopping rule prevents result shopping.

## F. Optimization, learning, deployment and communication

### 53. What did the DSPy pilot demonstrate?
**Short answer (EN):** It completed a corrected bounded optimization pilot, but validation remained 0.9201 and the selected prompt did not change.
**中文解释：** 这是已执行但未测得收益的结果，不是功能没跑。
**Evidence:** DSPy gate status and research results.
**Common mistake / follow-up:** Mistake: claiming the prompt optimizer improved quality. Ask how you would test independent generalization.

### 54. What is required before claiming prompt optimization generalizes?
**Short answer (EN):** Correct labels, frozen metric, separated training/development data, a held-out set, enough samples, and a preregistered selection process.
**中文解释：** 优化结果不能只用搜索时参与调参的数据证明。
**Evidence:** DSPy protocol and evaluation design.
**Common mistake / follow-up:** Mistake: using validation as training feedback repeatedly. Ask how to reserve a final test set.

### 55. How does LinUCB explore?
**Short answer (EN):** It combines predicted reward with an uncertainty bonus, so actions with less evidence can be selected when alpha is positive.
**中文解释：** 探索率由不确定项与 alpha 控制。
**Evidence:** backend/app/learning/contextual_bandit.py.
**Common mistake / follow-up:** Mistake: describing it as deep reinforcement learning. Ask how the confidence term changes over updates.

### 56. What is the limit of the CPU policy result?
**Short answer (EN):** It is a descriptive gain in a synthetic simulator, with higher resource use; it does not demonstrate live LLM generalization or weight updates.
**中文解释：** 这是策略层模拟学习，不是模型训练。
**Evidence:** V3 policy report.
**Common mistake / follow-up:** Mistake: claiming improved DeepSeek behavior. Ask what real-world evaluation would be needed.

### 57. What did experience-guided execution show?
**Short answer (EN):** Guided reward was 0.699111 versus 0.728536 without experience and 0.752580 for frozen LinUCB, so that configuration regressed.
**中文解释：** 负向结果只针对该方法与环境。
**Evidence:** experience-guided learning result.
**Common mistake / follow-up:** Mistake: claiming all memory or learning is harmful. Ask what mechanism the experience changed.

### 58. When is an Agent Lightning rollout training?
**Short answer (EN):** Only when eligible trajectories are consumed by an optimizer and actual parameter updates are recorded; a rollout alone is not training.
**中文解释：** 本项目记录有 rollout，但训练标志、optimizer steps 和 weight updates 都为零。
**Evidence:** native rollout record and learning/agent_lightning.py.
**Common mistake / follow-up:** Mistake: calling one trace model optimization. Ask for before/after checkpoint hashes.

### 59. What minimal environment is needed for GPU LLM training?
**Short answer (EN):** A compatible Agent Lightning version, supported Linux/CUDA stack, pinned VERL/vLLM/torch dependencies, licensed model, sufficient GPU memory, and verified training/evaluation checkpoints.
**中文解释：** CPU rollout 不证明 GPU optimizer 环境可用。
**Evidence:** official Agent Lightning v1.0 installation documentation and roadmap.
**Common mistake / follow-up:** Mistake: launching cloud GPUs before estimating model and optimizer memory. Ask how you would size the first run.

### 60. How do you explain the Compose version difference to a user?
**Short answer (EN):** The root file is a v1.0.0 compatibility example; the v2.0.0 Release attachment pins the stable registry images by digest.
**中文解释：** 明确 source build 与 published image deployment，避免拉错版本。
**Evidence:** docs/FINAL_DELIVERY.md, Release asset and container publication record.
**Common mistake / follow-up:** Mistake: trusting an unqualified compose filename. Ask how you verify remote digest matches the pinned file.

## Portfolio presentation

### 30-second introduction

**English:**<br>
“VoyageMind is a research-oriented travel-planning agent platform that combines a bounded LangGraph runtime, typed tool contracts, an OR-Tools constraint solver, independent validation, PostgreSQL persistence, and auditable model-cost controls. I built it to study agent engineering as a complete software system, not just prompt quality. The stable v2.0.0 product is released with reproducible research evidence and digest-pinned containers.”

**中文提示：**强调系统边界与工程完整性；不说预订平台或普遍领先。

### 90-second technical introduction

**English:**<br>
“VoyageMind separates language understanding from hard-constraint execution. A trip request enters a FastAPI service and is persisted before an AgentRun starts. LangGraph keeps a typed state and bounded tool loop; tools return data with source and freshness metadata. The model proposes candidates, OR-Tools optimizes the structured problem, and an independent validator checks implemented constraints before revisions and events are persisted. Live calls are disabled by default. When enabled, a budget is reserved before a request and settled from known usage, with uncertain charges retained as unknown.

“I also ran bounded evaluations across Direct, Sequential, Supervisor, Parallel, memory, reflection, DSPy, and CPU policy learning. Results were mixed: DSPy did not improve its validation score, natural-error reflection was not estimable, and experience guidance regressed in its pilot. I published the stable product separately from the incomplete advanced research scope.”

**中文提示：**说清一条产品链和一个真实正向、负向、不可估计结论。

### Five-minute architecture walkthrough

**English outline with suggested wording:**

1. **Problem and scope (40 sec):** “Travel planning combines ambiguous language with hard constraints and volatile data. VoyageMind is research-oriented and does not book travel.”
2. **Request path (70 sec):** “The API validates and stores a trip, then creates a run. LangGraph tracks tool calls and observations with step limits. The UI reads persisted run events.”
3. **Planning boundary (60 sec):** “The model provides semantic candidates; OR-Tools handles a finite structured optimization; a separate validator checks the result. Unknown route or inventory facts stay visibly uncertain.”
4. **Reliability (50 sec):** “Before live calls the budget ledger reserves cost. Usage is settled only when known. Idempotency, evidence persistence, revisions, PostgreSQL checkpoints, tests, and digest-pinned deployment address failure modes at different layers.”
5. **Research (70 sec):** “In a six-task Gate E pilot, Parallel matched two other multi-agent strategies at 6/6 with fewer calls than Supervisor, but the sample is small and the arms have different capabilities. DSPy validation stayed at 0.9201, natural-error repair rate could not be estimated, and experience-guided execution regressed. CPU LinUCB improved the synthetic V3 result, but did not train an LLM.”
6. **Close honestly (30 sec):** “The stable product is v2.0.0. Native Agent Lightning optimization, GPU weight training, independent blind review, and final AWS billing remain separate follow-up work.”

**中文提示：**这一讲稿将产品 GO 与 original full research PARTIAL_GO 分开，符合实际发布与证据状态。
