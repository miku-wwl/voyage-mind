# Volume II — Planning and Reasoning Architectures

> 本篇目标：理解模型提案、搜索策略、OR-Tools 优化和独立约束判断如何组合；认识“模型说可行”“求解器找到候选”和“现实已验证”是不同命题。

# Chapter 05 — Direct LLM Planning

![Direct 策略的数据流](../../../manual/diagrams/07-direct-llm.png)


Direct 策略让模型给路线候选。它能处理语义上下文和灵活偏好，但结果仍须转换成类型化字段、检查城市范围、日期和约束。自然语言听起来合理，不代表路线时长、价格和库存已经验证。独立评估器检查候选本身，而不读取模型给自己的成功声明。

阅读 backend/app/evaluation/planning_strategies.py 的 evaluate_direct_proposal 与 backend/app/agent/plan_schemas.py 的 proposal schema。将失败分类为范围错误、日期/预算冲突、遗漏必访点、错误可行性或未知字段缺失。报告保存 proposal、任务集 SHA、源码 SHA 和 evaluator 版本。

六任务真实前瞻试点中，Direct 与候选约束 Hybrid 都是 6/6、硬约束违规为零；它们评价的是同一组六个模型 proposal，不是十二个独立调用。样本太少、约束评分存在缺失边界，不能据此宣布策略等价或普遍胜出。Lab 05 重放已保存 proposal，不进行新模型请求。

### Direct 是候选基线，不是约束证明器

Direct 路径让一次模型规划产生结构化日程候选，随后由独立评价器将城市 ID 映射到项目参考数据，计算路线和模拟预算，再逐条运行约束检查。评价器不会悄悄修正原始模型候选；这一点使策略比较能够测到候选本身的错误，而不是测到另一个策略的改写。

Direct evaluator 对原始 proposal 保持只读。关键分支来自 backend/app/evaluation/planning_strategies.py:207：

~~~~python
failed_checks = [item["name"] for item in checks if item.get("passed") is not True]
if proposal.status == "FEASIBLE":
    task_success = expected_outcome == "FEASIBLE" and not failed_checks
else:
    task_success = proposal.status == expected_outcome and not proposal.days
~~~~

第一行只收集独立检查失败项。可行输出要求预期同为可行且没有失败检查；不可行输出则需要状态匹配并且不携带错误日程。这个 evaluator 因而能奖励正确声明不可行，但不会把违规 itinerary 当作“差一点成功”。

实际入口 evaluate_direct_proposal 的关键行为是：只有 FEASIBLE 候选才进入日程约束构造；若模型报告 INFEASIBLE 却仍携带日程，会追加失败检查；最终 task success 由预期状态和检查共同决定。其输入还保留 unknown_constraints_preserved，这可以区分“没有声称知道价格”与“错误填入模拟价格”。

旅行规划不是语言流畅度评分。一个候选至少需要满足日期数量与顺序、目的地范围、每天驾驶上限、预算加总、must-visit 与 excluded-place 条件。不可行请求正确返回 INFEASIBLE 也可算任务成功；硬塞一个违反约束的方案不能因为景点丰富而抵消失败。

**运行 Lab 05：**以保存的同一 proposal 运行 Direct evaluation；记录 raw proposal、expected outcome、independent checks 和 unknown 字段。比较时不要重新请求模型，也不要把6个任务记成12个独立模型样本。

**常见边界：**此研究 evaluator 的住宿/活动数据可能是模拟值；“独立验证”表示计算路径与模型候选分离，不代表所有旅行事实均经外部核验。样本量小，也不支撑普遍优于其它 agent 的结论。

**官方参考：**[LangChain structured output](https://docs.langchain.com/oss/python/langchain/structured-output) · [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/)

# Chapter 06 — ReAct

![ReAct 推理与工具观察循环](../../../manual/diagrams/08-react-loop.png)


ReAct 是可观察控制循环：选择 action → 校验并调用工具 → 读取 observation → 更新 state → 再决定下一步。仅在 prompt 中写“使用工具”并不能实现控制和权限。运行时需要动作白名单、步数/调用上限、工具错误处理与明确终止条件。

VoyageMind 的选择与执行节点位于 runtime.py。select_tools 读取 messages 与计数，执行器只接受已注册工具，工具响应随后成为 ToolMessage 和 observation。模型结果即使合法，也只是候选信息；之后仍有 deterministic optimizer 与 validator。外部网页和用户内容始终是不可信数据。

可观察日志应记录工具名、校验后的参数、结果状态、耗时、来源和状态变化；不得存隐藏推理。Lab 03 读取工具 schema，Lab 16 调用确定性失败注入测试，验证工具失败没有被冒充为成功。

### ReAct：只讨论可观察动作

ReAct 可以用“选择动作 → 工具调用 → observation → 更新状态 → 再决定”描述可见控制流程。本书不会复原隐藏思维链。工程上只需要保存对审计有用的动作名、公开参数、工具结果摘要、耗时、错误类型和最终校验；这让系统可诊断，又不把隐私敏感或无法验证的内部文本当事实。

VoyageMind 的 select_tools 根据步数、工具调用计数和最终化标志决定是否继续给工具权限。

运行时会根据剩余步数禁用工具：

~~~~python
force_tool_free_response = (
    state.get("tool_limit_finalization_used", False)
    or current_tool_calls >= settings.max_tool_calls
    or state.get("step", 0) >= settings.max_steps - 1
)
response = invoke_live_agent(
    messages, settings, state["run_id"],
    allow_tools=not force_tool_free_response,
)
~~~~

这段是边界控制，不是提示词建议。后续还检查模型是否违反了无工具响应合同；因此“模型说会停止”不是安全条件。源码：backend/app/agent/runtime.py。当接近上限，运行时会要求一条无工具响应；如果模型仍要求工具、返回空内容或没有留下一个可供 planner 检查的候选，运行失败关闭。下一节点由 route_after_agent 基于结构化消息和状态选择 execute_tools、draft_candidate 或结束。

一个可审计 observation 应至少回答：调用了哪个注册工具、参数是否合法、返回来自 fixture/static/live 哪种数据模式、是否成功、结果摘要是什么、是否引入未知值。不要把模型的一句“我已经查过”当工具证据。

**实验：**运行 Lab 02 与 Lab 03，检查工具调用次数到达上限时状态怎样变化；对比 observations 和 messages。本章实验只读本地 tests，不做新模型调用。

**失败分析：**工具失败可能是参数不合法、能力不可用、数据缺失、超时或 provider 错误；这些类别对恢复措施不同。将所有异常压成“搜索失败”会损失可操作诊断。

**面试追问：**如何展示模型实际调用了工具？使用持久事件和工具 observation；不要展示或声称复现隐藏推理链。

**官方参考：**[ReAct paper](https://arxiv.org/abs/2210.03629) · [LangChain tools](https://docs.langchain.com/oss/python/langchain/tools)

# Chapter 07 — Plan-and-Execute

![Plan-and-Execute 两阶段流程](../../../manual/diagrams/09-plan-execute.png)


Plan-and-Execute 先建立子目标，再执行步骤并在必要时重规划。计划应是可追踪的任务依赖和验证条件，而不是公开模型思维链。VoyageMind 的策略注册和运行时决定可用流程；数据收集完成后，候选进入统一的确定性规划与验证边界。

相较 ReAct，预先计划可以降低每一步重新决策的成本，但早期错误会传递到后续多个步骤。ReAct 更适合动态探索，却可能产生多余工具调用。选哪个策略需要在相同数据、权限和预算下比较任务成功、违规、调用数、延迟和成本。

Gate E 的多个策略臂能力不同，工具和 solver 通路不完全相同，因此研究不能把成败差异归因于“控制流架构”单因素。读 evaluation/planning_strategies.py 和 gate_e_protocols.py 的预注册配置，再查看 per-task result。Lab 05 用保存结果重放，不重启 live runner。

### Plan-and-Execute 与 ReAct 的执行边界

Plan-and-Execute 把工作拆成计划构造和步骤执行：计划是带顺序/依赖的候选结构，执行层逐步采取动作并记录结果；步骤失败时可调整计划。与 ReAct 的逐步决定相比，它可能让前置分解更可检查，但也可能让错误计划被一连串执行步骤放大。因此计划必须有类型、边界、成功条件和重新规划策略。

项目的比较实验用冻结策略配置与同一任务集评估 Direct、ReAct、Plan-and-Execute 等策略。阅读 backend/app/agent/strategies.py 的能力声明，再沿 planning_strategies.py 和 runner 查看实际调用、工具权限及评价，不要只凭策略名字判断功能。策略标签只代表该提交中的实现入口，并不意味着与论文中所有版本相同。

一个可复现实验表应包含：策略/提示版本、数据集 SHA、候选原文、模型请求数、工具事件数、timeout、评价器版本和任务级结果。计划本身需要检查重复步骤、缺少前置依赖、未定义终止状态以及调用超预算。若工具观察改变了可行性，就应显式重新计划而不是继续执行陈旧步骤。

**观察题：**在已有 ReAct vs Plan-and-Execute 结果中，列出每个任务的 action 数量和失败类型；然后解释为什么调用次数与完成率必须同时报告。不可把历史 runner 的重放写成新 live 实验。

**适用边界：**计划结构更清楚不自动代表成功率更高；模型生成的“计划”仍需由执行器与 validator 限制。对一两步确定任务，额外计划层可能增加成本和延迟。

**官方参考：**[LangGraph workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents) · 代码：backend/app/agent/strategies.py

# Chapter 08 — OR-Tools Constraint Optimization

![LLM 候选与 OR-Tools 独立约束求解](../../../manual/diagrams/10-hybrid-solver.png)


在 backend/app/planning/optimizer.py 的 optimize_itinerary 中，求解器在候选城市、活动、日期、交通和预算构成的空间内选择方案。硬约束限制合法解集；软偏好进入目标函数，决定可行方案间排序。把硬约束改成低权重罚分，会把“必须满足”变成“尽量满足”，属于建模错误。

简化问题：
~~~~text
x ∈ X
minimize c(x)
subject to g_h(x) ≤ 0 for each hard constraint h
and x must belong to the legal decision domain.
~~~~

金额在整数 minor units 中比较，时间统一为分钟，距离用米。单位转换必须可追踪，避免浮点币值或小时/分钟混算导致边界漏洞。

SOLVER_OPTIMAL 表示在当前数学模型和停止条件下已证明最优；SOLVER_FEASIBLE 表示找到候选但未证明最优；INFEASIBLE 表示当前模型无可行解；UNKNOWN 或 TIMEOUT 表示不能判断；INSUFFICIENT_DATA 表示输入不足。求解器状态不证明现实行程可行，输入可能是模拟或过期数据。

optimizer.py 的 validate_itinerary 与优化建模逻辑分开读。独立验证能发现一部分变量映射或序列化错误，但仅覆盖明确实现规则。Lab 06 只调整一个预算或驾驶阈值，观察 solver 和 validator 的反馈；不得把 UNKNOWN 改写成 FEASIBLE。

### 把日程变成 CP-SAT 变量

OR-Tools CP-SAT 处理整数模型。设天索引为 d、候选城市为 c，定义二元变量 x(d,c)=1 表示第 d 天选择城市 c；相邻天迁移用 y(d,a,b)=1 表示从 a 到 b。每天只能选一个城市：Σc x(d,c)=1。每个迁移只可连接上一天实际选择的起点与下一天的终点；must-visit 要求对应城市至少出现一次。整数费用以 minor units 表示，避免浮点舍入让预算约束边界不稳定。

实现位于 backend/app/planning/optimizer.py:276-383：

~~~~python
visit = {
    (day, city): model.new_bool_var(f"visit_{day}_{city}")
    for day in range(days)
    for city in keys
}
for day in range(days):
    model.add_exactly_one(visit[(day, city)] for city in keys)

for required in request.must_visit:
    required_key = _canonical_city(required)
    model.add(sum(visit[(day, required_key)] for day in range(days)) >= 1)
~~~~

接下来把 route cost、lodging cost 与模拟 activity cost 组成 total_budget，加入 total_budget <= budget_total_minor。驾驶上限不是一个可被 reward 抵消的惩罚，而是把不可用 arc 或超限 route 固定为 0。目标函数再考虑路线/天气惩罚和多样性、偏好奖励。硬约束描述允许集合，objective 只在允许集合内排序。

CP-SAT 状态必须分开读：OPTIMAL 是找到并证明最优；FEASIBLE 找到可行解但未证明最优；INFEASIBLE 已证明模型无解；UNKNOWN 代表限时内未确定。超时、数据缺失和已证明无解不能统一写“失败”。项目随后还调用 validate_itinerary 独立重算日期、驾驶、route availability、预算等约束，不把 solver status 当唯一安全边界。

**练习：**Lab 06 在局部输入把 120 分钟每日限制收紧，对照同一真实路线矩阵中的 231 分钟第一段，观察从可行转不可行；再恢复输入并验证。不要改写冻结历史结果。

**工程边界：**该 solver 只优化已建模的候选集与估算值。价格、住宿供给或未建模偏好不会因为求解得到 OPTIMAL 就变成真实事实。

**官方参考：**[Google OR-Tools CP-SAT](https://developers.google.com/optimization/cp/cp_solver) · [Constraint optimization](https://developers.google.com/optimization/cp)

# Chapter 09 — Hybrid LLM + Deterministic Solver

Hybrid 把语言理解和组合优化分成两个责任区：LLM 抽取意图并生成候选，确定性 solver 在已知结构化约束内求解，independent validator 再检查输出。这样可分别分析 proposal quality 与 optimizer correctness，但不会补足上游缺失的数据。

Freshness 与 provenance 决定真实 route matrix 是否能进入 solver。天气只按协议允许的规则改变偏好。住宿、门票、价格和库存仍可能是模拟或未知。结果必须携带来源，不应把历史 OSRM 观察说成当前导航或道路保证。

六任务 live prospective evaluation 中 Direct 和 candidate-constrained Hybrid 均为 6/6、0 hard violations；3 个任务 infeasible、1 个 insufficient data。两臂共享同一个 DeepSeek proposal，所以是配对评分而非两组独立模型样本。Hybrid 对某些不可行输出的 unknown 评分不完整，不能声称所有 unknown 字段都已保留。Lab 05 重放，Lab 06 离线改变约束。

### Hybrid 的数据契约：候选、求解和复核

Hybrid 不要求 solver 读懂自然语言。LLM 处理语义和候选范围；结构化 request 保存用户约束；OR-Tools 仅在固定候选与路线/费用证据中求解；validator 再独立检查结果。它的质量上限受候选覆盖、输入数据完整度和建模范围限制。如果 LLM 漏掉唯一可行城市，solver 不会凭空找回它；如果价格是模拟值，solver 的 OPTIMAL 也只是对模型中模拟数值成立。

阅读链路：runtime.py 的 draft_candidate → optimizer.py 的 optimize_itinerary → optimizer.py 的 validate_itinerary → services.py 的最终状态持久化。关注候选集合的来源和每个约束何时生效。Hard constraint 应建模为不可违反条件；软偏好以目标项进入优化。

目标函数把路线成本、实时驾驶时长、天气风险加到要最小化的代价中，把多样性与确认偏好作为奖励项：

~~~~python
model.minimize(
    sum(route_cost_terms)
    + sum(live_time_terms)
    + sum(weather_penalty_terms)
    - variety_reward
    - preference_reward
)
status = solver.solve(model)
~~~~

路线可行性与 budget 上限已经是之前加入模型的硬条件；目标函数只对可行集合排序。solver 后仍调用独立 validate_itinerary 再验一次。源码：backend/app/planning/optimizer.py:453-466。不要把惩罚权重设得足够大就称为硬约束，因为加权目标通常仍可用其它收益抵消。

六任务前瞻 pilot 将每个真实模型 proposal 同时交给 Direct 评价和 Candidate-constrained Hybrid；两策略各为 6/6，但这是同一组六项 proposal 的配对评估，不是12个独立模型任务。两边 zero hard violations，Hybrid 对3个不可行情形返回正确状态。未知约束在部分不可行输出中的 typed preservation 分数缺失，因此不能外推“所有未知字段都已保留”。

**Lab 05 输出表：**每一任务行同时记录 proposal SHA、candidate list、Direct checks、solver status、独立 validator、未知值、模型调用数。配对比较降低输入差异，但不会消除候选质量、工具能力或评分边界的混杂。

**面试追问：**Hybrid 一定优于 Direct 吗？不能这么说。需要在预注册、样本足够、评估一致且数据模式相同的任务集上验证泛化，并分别报告可行、不可行、未知与成本。

**官方参考：**[OR-Tools CP-SAT statuses](https://developers.google.com/optimization/cp/cp_solver) · [LangGraph graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

# Chapter 10 — Reflection and Dynamic Replanning

![Reflection 的有界修订与验证](../../../manual/diagrams/11-reflection.png)


Reflection 是有界修订控制流：validator 给出具名错误 → 选择允许修改的输入 → 重新优化或提案 → 再做独立验证 → 到达 round limit 后终止。不能对同一输出反复调用直到变绿，也不能在方案没改时声称“修复成功”。

运行时的 validate、replan 路由和 replan_count 决定是否继续；API service 保存 revision、原因和验证结果。路线或天气证据触发重规划时，应形成可追溯的新 revision，而不是覆盖前版历史。

自然错误实验的八个任务全部首轮成功，没有错误触发真实模型修订，natural-error repair rate 不可估计。Seeded-error 是控制性注入，必须与自然错误分开报告。Lab 07 使用明确标记的 seeded-error fixture，验证控制路径，而不是伪称复现自然失败。

### Reflection 是一个有上限的控制分支

Reflection 不是模型“反省过就更聪明”。在本项目中，触发条件来自 validator 的失败检查；replan 节点只接收失败摘要和当前候选，产生新的候选列表，然后回到 optimize 与 validate。每轮保留 before/after candidate、失败检查、回退类型和错误类，便于区分模型修订、确定性 fallback 与重复失败。

自然错误研究与 seeded-error 控制不能合并计算。自然错误 pilot 有8个任务首轮成功、自然错误数为0，因此没有触发真实修订，repair rate 不可估计。Seeded Error 是人为注入失败，用来验证控制分支是否能运行；它证明测试设计能走到 replan，不证明真实分布下的错误修复率。

评估修复时至少保存四个数量：可触发自然错误的任务数、实际自然错误数、尝试修订数、修订后独立检查通过数。比率的分母是实际观察到且可修复的错误，不能把零错误除出来说“0%”或“100%”。同时要检查新增错误、预算、重试次数与总时延。

**实验：**Lab 07 分两栏执行：自然错误数据只复核计数；测试注入走通控制路径。分别标记结果来源，禁止把 seeded repair 加入自然修复分母。

**常见故障：**模型把 validator 细节重复复述但未改变候选；replan 无界循环；fallback 改变候选范围却未记录；新候选通过局部约束但丢失用户 hard constraint。max_replan_rounds、完整 revision history 和重新验证是必需控制。

**面试追问：**错误数为零为何不是修复率为零？因为没有可估计的分母，研究只能说本样本未观察到自然触发机会。

**官方参考：**[LangGraph conditional edges](https://docs.langchain.com/oss/python/langgraph/graph-api) · 对照 backend/app/agent/runtime.py 的 replan 与 route_after_validation。
