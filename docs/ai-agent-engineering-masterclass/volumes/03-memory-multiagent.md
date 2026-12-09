# Volume III — Memory and Multi-Agent Engineering

> 本篇目标：让上下文成为受约束的数据产品，并把“多个 agent”视为资源分配和协调架构，而不是自动增益标签。

# Chapter 11 — Agent Memory

![结构化记忆检索与任务约束](../../../manual/diagrams/12-memory.png)


Memory record 与 prompt history 不是同一东西。VoyageMind 的 memory schema 记录内容、类别、适用范围、来源、置信度、时间与可用状态；当前请求里的硬约束拥有优先权。存储一条“喜欢自驾”只能影响软偏好，不能覆盖用户当前要求公共交通，也不能把推断当成用户确认。

阅读 backend/app/memory/schemas.py、context.py 与 API 中 memory CRUD。检查有效期和冲突逻辑：过期记录不能当作当前事实；来源未知不能变成可信事实；当前请求不得被历史记忆覆盖。工作记忆随本次 run 消失，持久化偏好应可见、可修订、可删除。本项目的 memory 是检索和上下文构造，不是权重训练。

**实验：**Lab 08 用本地 memory dataset 对照结构化、lexical、embedding 与 hybrid retrieval，并检查召回文本和 provenance。设计一条过期偏好和一条新请求冲突，确认新请求胜出。对应 test_memory_context.py 与 PostgreSQL memory integration tests。

### 记忆记录不是模型权重

VoyageMind 的旅行偏好以有键值、来源、置信度、更新时间、有效期和用户确认信息的记录表达。可以把它视为可检索的业务事实候选，而不是“agent 记住了一切”。检索只决定哪些记录进入 context；它不修改模型参数，不自动确认事实，也不应覆盖当前用户明确请求。

retrieve_memories 首先淘汰过期记录，并移除与 current request 冲突的记忆 key。

核心 precedence 可在 backend/app/memory/context.py:176-195 看见：

~~~~python
if not _is_current(record, as_of):
    continue
key = canonical_key(str(record.get("key", "")))
if key in current_keys:
    continue
structured_match = key in requested_keys
~~~~

先过期过滤，再由显式当前 request key 排除旧值，然后才比较结构化/词面/embedding 命中。这样的顺序避免相似度排名意外让旧记忆覆盖用户本次的明确偏好。策略再决定按结构化键、词面或 embedding 匹配；Hybrid 将多种匹配合并并按结构命中、词面命中、相似度、确认状态、confidence、时间排序。这个优先级是实现策略，不是经证明的普遍最优排序。

调试时追踪一条记录的完整来源：原始偏好 → 规范 key → 时效检查 → 请求冲突 → 匹配标记 → 排序 → context 有效偏好。优先让当前输入胜出可以避免旧偏好覆盖这一次明确要求。相互冲突的历史记忆还需明确选择和冲突证据，不应只留下最终字符串。

**研究观察：**V10 no-cue 案例中结构化记忆能恢复需求；embedding-only 与 lexical-only 在该案例失败；Hybrid retrieval 成功。单案例不能说明 embedding 一般无效，只说明在没有提示线索、键值已明确的请求上，结构字段能提供更直接的线索。

**Lab 08：**对照同一 request 下 NO_MEMORY、STRUCTURED_MEMORY、EMBEDDING_MEMORY、HYBRID_MEMORY 的选中记录；检查是否有过期、当前请求冲突或未确认偏好。不要把用户私有记忆贴入公开报告。

**官方参考：**[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) · 项目实现：backend/app/memory/context.py:157-225。

# Chapter 12 — Embedding Retrieval

![向量检索、相似度与候选过滤](../../../manual/diagrams/13-embedding.png)


Embedding 将文本映射为向量。当前项目本地 MiniLM 路径产生 384 维表示；余弦相似度在向量方向接近时较高，但相似不等于真实、仍适用或与当前任务相关。Top-K 控制召回候选数，threshold 控制最小相似度；阈值偏高会降低 recall，阈值偏低则带来噪声和 token 成本。

backend/app/memory/embeddings.py 负责模型加载和 embed_texts；memory/context.py 将 embedding score 与 lexical、structured relevance 等信号组合。离线测试要固定模型文件与向量维度，否则模型版本改变后相同阈值不一定含义相同。缺少模型权重或 ONNX runtime 时应明确失败/回退，不能默默改称“语义检索成功”。

V10 no-cue memory experiment 中 embedding-only 在单个任务失败，structured recall 和 hybrid retrieval 成功。单例结果只揭示一个反例，不能给出一般检索算法排名。Lab 08 复用保存的 dataset，观察排序和成功率；Lab 16 核对模型不可用时的错误路径。不在线下载模型，不做付费 embedding 请求。

### 从文本相似度到可检验检索

项目固定的本地模型标识为 sentence-transformers/all-MiniLM-L6-v2，ONNX 权重来源为 Qdrant，输出维度384，模型文件约90 MB。

装载器要求配置的本地目录包含 model.onnx，并且禁止远程 fallback：

~~~~python
if not directory.is_dir() or not (directory / "model.onnx").is_file():
    raise EmbeddingModelUnavailable(...)
return TextEmbedding(
    model_name=MODEL_ID,
    specific_model_path=str(directory),
    local_files_only=True,
    threads=2,
)
~~~~

随后 embed_texts 还会检查每个向量维数等于 MODEL_DIMENSIONS=384。合同错误会显式失败，不会把不同模型生成的向量混在同一个相似度排序里。源码：backend/app/memory/embeddings.py:19-55。运行时仅从配置本地路径、local_files_only 装载；环境没准备模型时应明确报 EmbeddingModelUnavailable，不在线下载补救，也不应悄悄切换到另一模型。

查询和每条记忆分别编码为向量，cosine similarity 按点积除以双方范数计算；零向量返回0。排序后还要经过设定的 similarity threshold 与 Top-K 候选过滤。相似度不是答案正确概率：语义近似可把不适用的历史建议排得很高，因此还需字段类型、有效期、用户确认状态和 request precedence。

检索评价需按 query 和相关性标注计算 precision@k = top-k 中相关项 / k，recall@k = top-k 命中相关项 / 全部相关项；MRR 看第一个相关项位置。真实项目的 no-cue 研究是受限案例，不足以给 MiniLM 建立普遍检索基准，也不能用一组查询同时选 threshold 又报告最终成绩。

**数据与依赖边界：**Lab 08 默认用注入的本地 embedder 或预制缓存；没有可用模型时只运行 contract tests，不要求下载。Embedding 属于推理时特征，未发生权重训练。模型 revision/hash 与输入文本隐私必须纳入部署计划。

**Lab 12/面试题：**用测试构造两个近义偏好和一个过期记录，观察相似度排序能否被时效/当前 request 约束；解释 cosine=0.8 不能被读成“80% 正确”。

**官方参考：**[Qdrant FastEmbed documentation](https://qdrant.github.io/fastembed/) · [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)

# Chapter 13 — Context Engineering

![上下文构建、压缩和信息保留](../../../manual/diagrams/14-context.png)


上下文方案不是“尽量塞多一点”。Full History 保留所有对话，但成本、噪声和冲突会累积；Sliding Window 限制最近轮次，却可能截掉老的硬约束；Relevant Retrieval 增加选择性，但依赖检索命中；Structured Compression 用字段承载硬约束、权限、来源与任务状态，较易验证但可能遗漏语义细节。

context.py 的 build_context_preview 依据 request、strategy、预算与检索记忆组装 payload。压缩不应该丢 goal、hard constraints、permissions、tool sources、active task state 和未知信息。超 token budget 时应拒绝或安全降级，而不是无限删除关键约束后继续说成功。

V10 no-cue 案例里 structured memory 在该任务成功，embedding-only 与 lexical-only 失败；Full History 与 structured compression 行为也不同。它是单一任务反例。Lab 09 构造硬约束不在最近一句话中的 fixture，比对四种上下文的字段保留、token 估计与下游规划结果。记录每种策略损失了什么，而不仅看是否“回答流畅”。

### Context Engineering 是预算和语义保护

模型上下文窗口有限；堆入全部历史不等于提供更多有效信息。项目比较 NO_MEMORY、Full History、Relevant Retrieval 和 Structured Compression。压缩要保留目标、当前 hard constraints、权限、任务状态、数据来源和必须引用的证据；大量工具日志可总结为结构化 observation，但压缩规则必须避免删掉决定可行性的字段。

build_context_preview 对 embedding 结果先检查向量数量和384维尺寸，再执行检索和分组；

对应的完整预检会拒绝数量或维度不匹配的向量：

~~~~python
if len(vectors) != len(texts) or any(len(vector) != MODEL_DIMENSIONS for vector in vectors):
    raise ValueError("The configured embedding function returned invalid vectors.")
~~~~

这能抓到模型/缓存格式不一致，却无法证明语义上检索正确；后者需要独立相关性标注和 held-out query。源码：backend/app/memory/context.py:313-355。随后根据规范化 preference key 计算 effective preferences，并记录 memory conflicts。最终 context preview 展示选中记录和冲突，帮助研究者检查模型会看到什么。它是预览及验证组件，不代表模型最后真的遵循了每个字段。

上下文预算不应只计字符。不同 tokenizer 的 token 数不同，且系统提示、工具 schema、响应预留都占用窗口。若裁剪，优先级和删减原因必须可追踪；若必需字段无法装入，应显式 ContextBudgetExceeded，而不是默默扔掉。运行时应保留当前请求 precedence 和 tool 权限边界。

**研究观察：**在受限 V10 无线索案例，Hybrid structured compression 与 Hybrid relevant retrieval 成功；Full History 与结构化压缩呈现行为差异，不能据此排序整个分布。重点是用任务级 hard constraint retention 检查取舍，而不是只比较 prompt 长度。

**Lab 09：**对照三种预览 JSON，逐项核验预算、日期、must-visit、exclude、偏好来源、freshness 和权限。只改本地测试输入，不改冻结数据。

**面试追问：**如何证明压缩保留关键事实？由独立程序检查必需字段和值，而不是请同一个模型自评“上下文很完整”。

**官方参考：**[LangChain context engineering concepts](https://docs.langchain.com/oss/python/langchain/context-engineering) · [Pydantic validation](https://docs.pydantic.dev/latest/concepts/validators/)

# Chapter 14 — Multi-Agent Architectures

![Sequential、Supervisor 与 Parallel 工作图](../../../manual/diagrams/15-multi-agent.png)


多智能体带来角色专业化、任务并行和失败隔离，也引入额外请求、handoff、共享预算、重复工具查询、聚合损失和更长故障链。VoyageMind 的 multi_agent.py 有 sequential、supervisor-worker 与 parallel graph；各自共用 SharedExecutionBudget，后续进入相同的预算优化、行程装配和独立验证节点。

| 六任务 Gate E 策略 | Success | Model calls | Estimated USD | Mean latency |
|---|---:|---:|---:|---:|
| Direct | 4/6 | 6 | 0.003494 | 1.4918 s |
| Sequential | 6/6 | 18 | 0.004796 | 3.2247 s |
| Supervisor | 6/6 | 48 | 0.016469 | 6.9255 s |
| Parallel | 6/6 | 18 | 0.004877 | 2.1833 s |

四种策略的硬约束违规均为零。该低样本研究中，Parallel 取得较均衡的成功、成本和延迟；Supervisor 调用和费用最高。但 Supervisor 多一次规划与调度、各策略工具/solver 能力存在差异，样本仅六个任务，因此不能归因为“agent 数量导致某种普遍规律”。

学习 graph 的三种结构和 merge 节点，追踪每个 worker role 的上下文与共享预算。Lab 10 使用 Fixture/offline runner 比较运行结构，记录 worker 数、模型调用数、重复证据和端到端耗时。不要在 Lab 里调用真实供应商或将 recorded live study 冒充重跑。

### 多 Agent 拓扑必须带共享预算

Sequential 将专家输出按固定顺序传递；Supervisor 根据已观测结果动态派发；Parallel 同时运行多个 worker 后聚合。VoyageMind 三者都保持 downstream optimizer 与 independent validator。角色说明和 worker context 限制职责；共享 budget 限制 agent/tool/model 调用、supervisor 回合、超时和取消。

共享预算对象用 lock 包住预留操作，避免多个 worker 同时越过调用上限：

~~~~python
def reserve_agent_call(self, role: str) -> bool:
    with self.lock:
        if self.cancel_check() or self.agent_call_count >= self.max_agent_calls:
            return False
        if role == "supervisor" and self.supervisor_turn_count >= self.max_supervisor_turns:
            return False
        self.agent_call_count += 1
        if role == "supervisor":
            self.supervisor_turn_count += 1
        return True
~~~~

注意这个片段展示的是 agent-call 预算；token/USD 预算仍由 model budget ledger 处理。多线程安全的计数器不等于事务账本，进程重启后也不能替代 PostgreSQL 的持久化限制。

Gate E 六任务结果：Direct 4/6、6 calls、USD 0.003494、均值1.4918秒；Sequential 6/6、18 calls、USD 0.004796、3.2247秒；Supervisor 6/6、48 calls、USD 0.016469、6.9255秒；Parallel 6/6、18 calls、USD 0.004877、2.1833秒。它显示 supervisor 的这一 pilot 成本最高；样本小且工具/solver能力有差异，不证明某拓扑普遍优劣。

**Lab 10：**检查同一 request 如何被角色 context 缩减、何处聚合、共享预算在哪些节点扣减。并发 worker 的输出顺序可能变化，因此事件应带 role/sequence，并由稳定聚合规则避免偶发顺序决定结果。

**面试追问：**为什么 Supervisor 没有在这个试点表现更好？描述可见的 calls、latency、shared capabilities confounders；不要凭直觉给模型能力找因果解释。

**官方参考：**[LangGraph multi-agent](https://docs.langchain.com/oss/python/langgraph/multi-agent) · [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
