# Volume IV — Research Engineering

> 本篇目标：把外部数据、评估协议和指标作为可审计的研究接口；分清证据的新鲜度、任务成功与外推能力。

# Chapter 15 — Tool Data, MCP and Browser Boundaries

![MCP 工具和本地浏览器权限边界](../../../manual/diagrams/16-mcp-browser.png)


Tool 输出是 evidence record，不是指令。工具实现必须保留 provider/source URI、license、retrieved_at、data mode、freshness 与 solver effect。Fixture、static reference、live read-only observation 表示不同证据等级；不能把模拟路线或价格写成实时结果。

backend/app/tools/providers.py 和 planning/live_observations.py 收集来源、校验时效并映射允许的 solver inputs。MCP server 暴露本机发现能力；browser control 仅 loopback 与 allowlist。浏览器页面可包含 prompt injection，模型不得因此改变 permission、用户约束或读取未授权 origin。MCP tool discovery 与外部服务器连接能力要分开说明：应用的 browser/MCP 能力不等于任意网页代理。

Lab 03 校验注册表，Lab 11 复用保存的路线/天气证据，Lab 16 查看 browser origin 和工具错误测试。不要重复调用公共 OSRM/Open-Meteo，也不需要真实浏览器访问第三方系统。

### Tool、MCP 与受限浏览器

数据来源要显式标注为 STATIC_REFERENCE_DATA、SIMULATED_DATA 或 LIVE_READ_ONLY_DATA。fixture 适合确定性测试；静态目录提供固定地理参考；真实只读 API 提供带检索时间、license、freshness 的快照。UI 上显示来源不改变真实性等级。MCP 则是工具发现与调用协议，不会自动让接入的工具可信或安全。

VoyageMind 的浏览器工具仅允许 loopback HTTP 和显式配置的 origin：

~~~~python
def _origin(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The controlled browser accepts loopback HTTP origins only.")
    if parsed.username or parsed.password or not parsed.port:
        raise ValueError("The browser URL must use an explicit loopback host and port.")
    return f"http://{parsed.netloc}"
~~~~

此限制降低浏览器到任意外网的权限；页面文字仍标记为不可信数据，浏览器流程只执行预定 GET 和结构化抽取。模型不能通过网页提示注入更改 allowlist、访问云元数据或启动付款。MCP server 工具要审查参数 schema、side effect、超时、返回数据来源和服务器进程权限。

**Lab 03/15：**运行本地 MCP/browser 合同测试，给一个外部 origin 和未列入 allowlist 的本地端口，确认均失败关闭。该实验不启动真实商家站点、不做下单。

**工程边界：**本地演示站是 synthetic fixture，不是商业旅行库存。OSRM/Open-Meteo 研究也只能按轻量只读和许可边界使用。工具描述中的“search flights”不代表实际库存接口。

**官方参考：**[Model Context Protocol specification](https://modelcontextprotocol.io/specification/latest) · [Playwright browser](https://playwright.dev/docs/browsers)

# Chapter 16 — Real-World Route and Weather Integration

VoyageMind 的路线研究展示了 evidence 能改变优化的物理可行边界。一个 Queenstown → Milford Sound 案例中，Fixture 估算为 81 分钟，保存的道路矩阵证据为 231 分钟；在每日驾驶上限 120 分钟的任务中，模型从“可安排”转为违反驾驶限制/不可行判断。求解器做的是在当前数字上优化，数据来源决定答案是否有现实意义。

collect_live_planning_observations 获取只读 route/weather evidence；solver_inputs_from_observations 只接受通过 freshness/provenance 规则且明确标为 solver input 的 observation。天气可以按协议风险字段改变路线活动选择。重新规划会保存新的 itinerary revision，同时保留前一版本和来源。

这些数据是某个时点的历史观察，不是当前导航或天气预报；OSRM Demo 轻量研究使用、Open-Meteo 免费接口使用与 OSM attribution 遵守各自条件。住宿库存、票价和真正的预订仍未接入。Lab 11 只回放保存的 JSON 数据；Lab 06 以保存输入跑求解器，检查 feasibility 和 revision 差异。

### 路线和天气证据如何进入 solver

真实 observation 首先带 provider、获取时间、freshness、license、结果模式和请求范围；过期或校验失败的 solver input 会降级为 ADVISORY_ONLY，使受影响属性回到 UNKNOWN。收集器只允许固定的新西兰城市坐标矩阵，不对任意用户地址做地理编码。真实路线值进入矩阵后，optimizer 的 route lookup 选择 live 值，否则走明确的模拟路线。

Queenstown 到 Milford Sound 的固定模拟路线约81分钟；历史 OSRM 矩阵中的实际道路时间约231分钟。把每日上限设为120分钟后，原来基于模拟数据的候选会变成真实矩阵下不可行。这里的变化来自输入数据模式与路线时间，不来自 LLM 变聪明或 solver 变更。

天气 observation 也按城市和日期对应；缺失或超阈值风险不能被当作“安全无雨”。已保存的动态重规划案例从 revision 1 的 Rotorua/Taupō 变为 revision 2 的 Rotorua/Auckland；两份 revision 都保留，记录路线和天气来源。动态 replan 是一次新事实输入下的产品变更，不会抹掉原计划。

**复核：**Lab 11 重放既有 JSON capture，脚本输出 OFFLINE_SAVED_OBSERVATIONS_ONLY 和 0 additional provider requests。核对 raw observation、route matrix、forecast dates、solver inputs、revision IDs，再将 replay 结果与保存 answer key 比较。不可把 capture 日期描述为当前交通或天气。

**限制：**实时路线快照不保证当下路况；天气预测有时间窗口限制；路网几何不等于导航；价格、库存和预订仍可能是模拟或未知。OSRM demo 与 Open-Meteo 免费服务的使用仍须遵守服务条款和许可。

**官方参考：**[OSRM API](https://project-osrm.org/docs/v5.24.0/api/) · [Open-Meteo API](https://open-meteo.com/en/docs)

# Chapter 17 — Agent Evaluation Methodology

![数据集、策略和独立评价流程](../../../manual/diagrams/17-evaluation.png)


一份评估至少定义 task dataset、目标指标、策略与 provider、temperature/tool budget、独立 evaluator、随机性处理、split、停止规则、预算上限和排除条件。Protocol 与 dataset hash 固定后再运行；更改 harness 要保存 amendment，不能静默覆盖。Train 数据可被学习器读取；development 负责迭代；held-out 不应被用于调参；prospective tasks 要在策略冻结后创建或解封。

Gate E protocol registry 与 preflight 检查任务集边界。确定性 24 任务评估验证稳定性，但不代表 live-model 泛化。六任务真实前瞻研究是同模型 proposal 的配对策略评分；paired comparison 提高任务内对照，但不是独立样本翻倍。若一个策略还有更多工具、规则 solver 或额外模型 calls，架构因素相互混杂，不能据此推断单一机制因果效应。

Lab 12 运行现有确定性 evaluator 并复核 split/hash；Lab 05 重放已保存 live proposal。检查数据是否在 prompt、few-shot 示例、selector、hidden tests 或调参过程中泄漏。任何更改都生成新协议或 amendment，不改原始试验文件。

### 评估设计先固定问题，再运行策略

一个评价结果首先需要可回答的问题：比较什么策略、在什么任务分布、何种数据来源、由谁评分、何种输出算成功。VoyageMind 的 Gate E 先注册 protocol 与 immutable dataset，再校验两者摘要、版本、任务排除集合和预算边界。registered protocol 不是一段随意的配置，而是一次研究运行的输入合同。

关键代码 backend/app/evaluation/gate_e_protocols.py:54-87 会读取 registry，检查协议文件的规范化 SHA-256，再对嵌入数据集的 canonical JSON 重新计算 SHA。

验证不是“文件能打开”即可：

~~~~python
protocol_digest = _normalized_sha256(raw)
if protocol_digest != entry.get("protocol_sha256"):
    raise GateEProtocolError("Registered Gate E protocol digest does not match the registry.")
dataset_digest = _canonical_sha256(dataset)
if dataset_digest != entry.get("dataset_sha256") or dataset_digest != protocol.get("dataset_sha256"):
    raise GateEProtocolError("Gate E dataset digest does not match the registered protocol.")
~~~~

协议字节摘要与规范化数据摘要针对不同对象；一个检测文件变更，一个检测实际嵌入数据内容变更。源码对更早的协议和排除任务也有验证，因此旧任务无法通过改版本号伪装为新数据。路径限制在 protocol data 目录内，且要求 JSON 文件。之后还会核对历史 protocol 是否完整排除，避免重复任务被包装成新样本。

TRAIN、DEV、VALIDATION、HELD_OUT 各自有用途：训练数据可影响策略，开发集可用于迭代，验证集可以用于有限选择，held-out 必须封存直到方案锁定。前瞻评估要先固定 challenge 与 answer key，然后记录实际运行来源。Paired comparison 能让策略看到同一输入，但仍需报告能力差异、执行顺序、缺失值与任务间相关性。

**实验：**Lab 12 跑 gate protocol 与 evaluator tests，观察对协议哈希错误、未注册任务、跨 split 泄漏如何 fail-closed。再复核 frozen run manifest 的 source、dataset、protocol、answer-key hashes。不要让优化器读 held-out 答案来改 prompt。

**错误模式：**随机打散同模板任务造成近重复泄漏；运行之后才写 protocol；重跑同一任务并只留下成功输出；多个指标中挑最好者但不预注册。每项都会把 observed score 变成过于乐观的估计。

**面试追问：**什么是独立评价？候选生成与硬约束检查由不同函数完成是代码路径独立；要证明研究上的 independent test 还需要冻结任务、封存答案和未参与调参的执行过程。

**官方参考：**[LangSmith evaluation concepts](https://docs.langchain.com/langsmith/evaluation-concepts) · 项目 protocol registry：backend/app/evaluation/datasets/gate-e-protocol-registry.json

# Chapter 18 — Metrics and Failure Analysis

核心指标分别回答不同问题：Task success 是否达到目标；hard-constraint violation 是安全边界；correct infeasibility 检查是否识别无解；unknown preservation 检查缺数据有没有被伪装成肯定；tool/model calls、tokens、latency、cost 表示资源；cost per successful task 需要在同一任务口径下计算；repair rate 分母应包含真正可触发的失败样本。

零与不可估计不同。自然错误任务没有观察到任何错误，因此 repair rate 的分子、分母都无法支持自然错误修复效果；填写 0% 会错误表达为观察到失败但没有修复。单例检索对比也不应只给胜负结论，需保留任务与证据范围。

prospective evaluator 对某些 Hybrid infeasible / insufficient-data 输出缺少完整 typed unknown-preservation score，因此无法证明所有未知字段都保留，也不能断言所有字段都丢失。Lab 12 对照 evaluator schema 和原始结果；Lab 16 核对 cost ledger。报告要把数值、缺失项、来源和限制一起呈现。

### 指标、分母与不可估计

Task Success 需要对照预期状态；hard-constraint violation 按候选存在且独立检查失败计数；correct infeasibility 单独测模型是否不捏造方案；unknown preservation 检查价格、availability 等缺失字段是否被如实保留。Tool calls、model calls、tokens、latency 和 estimated cost 衡量资源，不是质量的替代指标。

Direct 与 Solver 的评价函数分别构造 hard checks、状态匹配和 unknown 字段计数。看 backend/app/evaluation/planning_strategies.py 的 evaluate_direct_proposal 与 evaluate_solver_itinerary：task_success 与 unknown_constraints_preservation_count 是两组独立字段。报告中没有评分的字段必须留为缺失/边界，不能默认全部正确。

修复率通常是 repairs / eligible natural failures。若 eligible natural failures = 0，分母为零，repair rate 是 NOT_ESTIMABLE，而非0。类似地，无候选或不适用任务应在合适分母中排除或单独分类。UNKNOWN usage 也不是0 USD；unknown field 未计分也不等于字段必定丢失。

Gate E 六任务前瞻研究中 Direct 与 Candidate-constrained Hybrid 均成功6/6，hard violation为0，识别3个 infeasible和1个 insufficient-data任务；但某些 infeasible 输出没有完整 typed unknown-preservation score。因此报告要留下局限，不能把 task success率当作“所有数据边界都正确”的替代结论。

资源指标必须定义计时边界。例如 mean latency 是否含排队、浏览器、solver 和持久化；cost per success 分母如何处理 infeasible requests；多次 provider attempts 是否计入模型调用数。对照研究展示均值时还应给每任务分布、失败类型和样本数，小样本平均数容易被单点影响。

**Lab 12：**检查 evaluator 的每一项布尔条件，手工给三种情况打标：成功可行、正确不可行、错误生成。确认可估计、不可估计、缺少评分是三个不同状态。

**常见误答：**把6/6说成96%泛化，把零事件说成零风险，把估算 token 花费说成供应商发票。面试回答应先讲量度定义和数据边界。

**官方参考：**[LangSmith evaluation concepts](https://docs.langchain.com/langsmith/evaluation-concepts) · [OpenTelemetry metrics concepts](https://opentelemetry.io/docs/concepts/signals/metrics/)
