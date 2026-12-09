# Volume I — Foundations and Runtime

> 本篇目标：从一次模型请求追到一个可持久化的 agent run，分清模型输出、工具证据、图状态和产品数据库各自的职责。

# Chapter 01 — LLM Engineering Fundamentals

![模型输出到结构化验证的边界](../../../manual/diagrams/04-structured-validation.png)


## 一次请求不只是文字输入

LLM 请求至少包含角色消息、上下文 token、工具 schema、采样参数、输出上限、timeout 与 provider 标识。响应可能是自然语言、工具调用、结构化对象、拒答、截断或格式错误。Prompt 规定任务意图，Pydantic/JSON Schema 规定可解析的字段形状，服务器端验证才决定数据能否进入业务逻辑。这三个层次不能互相替代。

阅读 backend/app/agent/provider.py 的 live_model 与结构化输出函数。live_model 在创建客户端前要求模型 provider、版本化价格、正的单次和 batch cap。温度设为零也不保证确定性或正确性。请求 token 预估是预算保护的保守估算，不等于供应商 tokenizer 的计费值。实际 usage、provider request ID 与脱敏后响应证据会单独记录。

生命周期：messages 与工具定义 → 成本预留 → 有时限的 provider 请求 → 解析与 schema 验证 → 脱敏和保存证据 → 已知 usage 结算；无法判定是否计费时写 UNKNOWN。未知不等于零，token 单价估算不等于账单发票。错误要区分网络失败、超时、供应商限流、usage 缺失、解析失败和 schema 拒绝。

**阅读与实验：**先看 provider.py，再看 backend/app/agent/budget.py 的 reserve_model_call 和 settle_model_call。执行 Lab 03、04 和 16，使用离线或 fixture。测试从 backend/tests/test_agent_runtime.py、test_domain_and_tools.py 与 test_model_budget.py 定位。不得公开隐藏推理；调试只使用请求、公开工具参数、结果、状态差异和脱敏错误。

### 学习目标与请求生命周期

学习完成后，应能沿一次请求说明角色消息、工具 schema、采样配置、输入/输出 token、timeout、usage 回执和结构化校验如何相接；还要能指出哪些失败发生在供应商之前，哪些发生在响应之后。模型给出的 JSON 只有“形状可能正确”，并不代表目的地、日期或硬约束已经成立。解析、领域校验、规划和独立验证是四道不同的边界。

项目的 live provider 入口先检查费用上限和价格版本，再创建客户端。摘录来自 backend/app/agent/provider.py:201：

~~~~python
if settings.max_cost_usd <= 0:
    raise RuntimeError("LIVE_MODEL is disabled while the per-run model cost cap is USD 0.")
if settings.max_batch_cost_usd <= 0:
    raise RuntimeError("LIVE_MODEL is disabled while the shared batch API budget is USD 0.")
if settings.model_provider not in LIVE_MODEL_PROVIDERS:
    raise RuntimeError("A live model provider must be selected before model invocation.")
~~~~

前两项是运行许可门，第三项限制允许的 provider 集合。它们并不估算最终账单；实际调用前还有项目账本预留，调用后才根据 usage 结算。响应没有 usage 时必须进入 UNKNOWN 处置，不能默认为零费用。采样温度为零也不能保证输出确定或正确。

**阅读顺序：** provider.py 的 live_model → propose_live_candidates / invoke_live_agent → budget.py 的 reserve_model_call 和 settle_model_call → 响应证据持久化。SSE 会发送应用事件；它不等同于把模型的每个 token 流式转发到浏览器。要分别检查模型调用、Agent 状态和持久事件三个通道。

**实验与故障：**运行 Lab 04 与 Lab 16 的本地测试，观察 malformed JSON、schema 拒绝、provider 失败类型和 UNKNOWN usage 的差异。不要为实验连接真实 provider。常见误答是“JSON mode = 可靠结构化输出”或“timeout = 一定没有被计费”。

**面试追问：**若 HTTP timeout 发生在服务端已完成推理之后，系统凭什么把费用记作零？正确回答是：没有可靠 usage/账单证据时不能断言为零，应保留 reservation 或转为 unknown，并通过 request ID 后续对账。

**官方参考：**[LangChain models](https://docs.langchain.com/oss/python/langchain/models) · [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/)

# Chapter 02 — From Chatbot to Workflow to Agent

![有界 Agent 的工具调用与验证循环](../../../manual/diagrams/01-agent-loop.png)


Chatbot 主要围绕用户轮次回复；workflow 的步骤由程序预先指定；agent 在有限控制循环中根据 state 选择 action，读取 observation，再更新 state。一次 LLM 调用不会自动构成 agent。

VoyageMind 接受旅行目标与硬约束。模型可收集信息或给候选，但工具注册表限制动作，AgentState 保存 messages、step、tool_call_count 与 observations；有界图随后把候选交给确定性 planner 和独立 validator。这是 agent 控制与业务约束分离的关键。

AgentState 不是 ORM 的 Trip 或 AgentRun。前者服务于单次图执行，后者支持产品查询、事件持久化和 revision 历史。LangGraph 的 message reducer 有追加语义，普通字典字段则通常是节点更新；分析 state 时必须知道具体字段 reducer。

runtime.py 的 select_tools 在步数或工具调用接近上限时会撤销工具权限，要求一个最终无工具响应。若模型仍请求工具、产生空响应或耗尽步数，运行显式失败，不无限重试。Lab 01 创建 Fixture 行程，Lab 02 对比 graph event、Trip 记录与 itinerary revision。画一个状态所有权图：执行态、产品实体和 event stream 分属不同存储用途。

### 从对话轮次到有界控制循环

聊天机器人可以在一个 turn 内直接给答复；workflow 按已知步骤执行；agent 则在循环中基于 state 选择 action，读取 observation，再决定继续或结束。名称不是判据：只有一个被调用的 LLM 仍可能只是生成器。VoyageMind 的 agent 具有工具注册表、步数/工具调用上限、候选规划、solver 和独立 validator，因此模型不能自行宣布旅行约束已经满足。

实际图状态在 backend/app/agent/state.py 中声明：

~~~~python
class AgentState(TypedDict, total=False):
    run_id: str
    trip_id: str
    request: dict[str, Any]
    messages: Annotated[list[AnyMessage], add_messages]
    step: int
    tool_call_count: int
    observations: list[dict[str, Any]]
    candidate_cities: list[str]
    validation_results: list[dict[str, Any]]
    replan_count: int
    status: str
~~~~

messages 使用 add_messages reducer，图节点更新它时按消息语义合并；普通字段则由节点返回的新值更新。trip_id 关联业务旅行，run_id 标识一次执行；二者都不是 LangGraph thread_id 的替代品。把这几个标识混淆会导致恢复错误、事件串线或把一次重试误当新旅行。

分析一次运行时画三列：执行图状态、数据库业务对象、对用户可见事件。明确每一列的来源、持久化时机和恢复方式。随后比较 Lab 01 中 Fixture 的相同控制边界；Fixture 只替换模型行为，不消除 solver/validator。

**失败边界：**工具返回内容、网页文本和模型候选都属于输入数据，不能授予新的权限，也不能覆盖用户硬约束。最大步数或工具次数耗尽时应终止或回到安全的工具免除响应，不无限递归。

**面试追问：**怎样证明系统不是简单的 API wrapper？讲控制边界、受限工具、状态转换、独立确定性求解和持久证据，并区分产品能力与模型智力。

**官方参考：**[LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

# Chapter 03 — LangGraph Runtime

![LangGraph 运行状态与持久化边界](../../../manual/diagrams/02-graph-persistence.png)


backend/app/agent/runtime.py 的 build_graph 建立 StateGraph 并注册 select_tools、execute_tools、draft_candidate、optimize、validate、replan 与 finish，再通过条件边选择下游节点。主路径：START → 选择工具 ↔ 执行工具 → 草拟候选 → 优化 → 验证 → 结束；失败或可修订结果可走有界 replan 分支。图只组织状态转换，不证明任何节点语义正确。

build_graph 可使用 PostgreSQL checkpointer，run_graph 以 run/thread 配置执行或恢复。Checkpoint 保存恢复需要的 graph state；Trip、AgentRun、ItineraryRevision 保存产品当前状态；事件记录和 SSE 供界面显示过程。这些边界若混为一谈，容易把“最后一次 state”误认为完整业务审计轨迹。

从 runtime.py 节点实现开始，再看 backend/app/api/services.py 的 run_agent_task 如何创建 event sink、处理取消、调用图并写回 Trip。最后读 router.py 的 stream_run_events。中断后的 resume 必须沿用正确 run/thread 关联；重试不应把旧工具结果伪装成新观察，也不应清零项目预算。

**实验：**Lab 02 逐步静态追踪条件分支；Lab 16 复用 PostgreSQL 持久化测试，检查服务重启后行程可读。比较 trip ID、run ID、thread ID：它们标识不同生命周期对象。

### StateGraph、路由与恢复

图的节点封装一次可观察的状态变换，边表达合法的后继关系，条件边根据显式状态选下一步。build_graph 在 backend/app/agent/runtime.py:538-559 注册节点和边：

~~~~python
graph.add_node("select_tools", select_tools)
graph.add_node("execute_tools", execute_tools)
graph.add_node("draft_candidate", draft_candidate)
graph.add_node("optimize", optimize)
graph.add_node("validate", validate)
graph.add_node("replan", replan)
graph.add_edge(START, "select_tools")
graph.add_conditional_edges("select_tools", route_after_agent, ...)
graph.add_edge("optimize", "validate")
graph.add_conditional_edges("validate", route_after_validation, ...)
graph.add_edge("replan", "optimize")
return graph.compile(checkpointer=checkpointer)
~~~~

逐行读时先找节点函数的输入/返回字段，再找条件函数返回的标签，最后确认标签映射中的目标节点。特别检查 validate → finish | replan：修订不是重复调用原节点，而是先生成受限的新候选，再重新经过 optimize 和 validate。由于失败也有显式出口，图拓扑是运行策略的一部分。

Checkpoint 是恢复图执行所需的状态快照；它不自动等于完整业务审计记录。Trip、AgentRun、Revision、工具事件与 usage ledger 有各自的数据库模型。中断后沿原 run/thread 配置恢复；用户新建旅行则应创建新的业务标识。interrupt 用于在节点边界停下，取消检查也需要通过明确的运行状态反馈。

**调试实验：**在 Lab 02 按运行时读一次成功路径和一次上限失败路径。为每个节点写出“输入字段、输出字段、副作用、事件”四元组。不要在实验中编辑冻结产品代码；用测试断言和源码追踪观察行为。

**常见故障：**节点更新字段名不匹配；conditional route 返回未映射标签；恢复时丢失 run/thread 关联；把 checkpoint 存在误解成所有外部副作用都自动 exactly-once。工具调用仍需幂等设计。

**官方参考：**[LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) · [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

# Chapter 04 — Provider and Tool Engineering

![模型 Provider 适配器结构](../../../manual/diagrams/03-provider-adapter.png)
![注册工具与可追溯工具证据](../../../manual/diagrams/05-tool-evidence.png)


Provider adapter 把内部消息和工具定义转换为供应商请求。VoyageMind 有 DeepSeek OpenAI-compatible API 路径、Bedrock ChatBedrockConverse 路径和通用兼容端点路径。工具 schema、JSON mode、tool choice、usage 字段和错误格式并不天然等价；每个适配器都需要针对性测试和真实响应证据。

项目历史账本记录了 DeepSeek 请求。Bedrock adapter 存在于源码，但 AWS 最终历史账单仍 pending，本轮没有调用 Bedrock。不能把“写了 adapter”说成“已完成供应商端到端发布验收”。

backend/app/tools/registry.py 中 Pydantic 参数模型和已注册函数构成工具边界。模型给出的名称与 args 都不可信：执行器只能查注册表、验证参数、执行调用、捕获错误并把结果作为 observation 返回。网页内容和用户文本也是不可信数据，不得改变权限或原始硬约束。

当前工具数据可能来自 fixture、静态引用或只读真实来源。工具名 search_flights 不代表商业库存，也不能把推荐行程提交为预订。Lab 03 比较 schema 和参数对象；Lab 04 复现脱敏后的解析失败；Lab 16 检查 timeout、unknown usage 和 reservation failure。

### Provider 适配与 Tool Registry

Provider adapter 负责协议转换，不负责旅行数据真实性；工具负责执行一个经过验证的能力，不负责证明最终行程可行。backend/app/tools/registry.py 的工具通过 Pydantic 参数模型限制输入：

~~~~python
class RouteArgs(BaseModel):
    origin: str = Field(min_length=1, max_length=100)
    destination: str = Field(min_length=1, max_length=100)
    transportation: Literal["driving", "public_transit", "flight", "mixed"] = "driving"

@tool("search_accommodation", args_schema=AccommodationArgs)
def search_accommodation(destination: str, nights: int, travellers: int) -> str:
    return json.dumps(env.simulated_accommodation(destination, nights, travellers))
~~~~

Literal 限定枚举，长度和数值边界在工具执行前验证。工具注册表只暴露明确允许的函数；未知名称和错误参数都应失败关闭。注意注释与 TOOL_DATA_MODES：住宿和航班结果是 SIMULATED_DATA，不是实时库存；地点引用也不等同于具体景点名单。

DeepSeek 通过 OpenAI-compatible 客户端走官方 API endpoint；研究累计请求主要来自这一 provider。通用兼容端点需要显式 base URL。Bedrock adapter 在产品代码中存在，但本项目没有完成 AWS 最终账单对账，所以不能把代码存在写成当期 Bedrock 端到端发布验证。协议层成功也不证明供应商语义或服务可用。

**阅读实验：**打开 tools/registry.py、agent/provider.py 与 test_domain_and_tools.py，从 schema 跟到返回 observation。用一个超长目的地字符串或未知交通方式观察拒绝；不要绕过 registry 直接调用底层 simulated environment。

**安全边界：**provider key 从配置 Secret 类型读取，不能进入错误消息；工具结果需要来源和数据模式标注。工具参数有 schema，不意味着执行权限可被模型扩充。

**官方参考：**[LangChain tool calling](https://docs.langchain.com/oss/python/langchain/tools) · [Pydantic validation](https://docs.pydantic.dev/latest/concepts/validators/)
