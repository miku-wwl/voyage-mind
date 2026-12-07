# 第 15 章　Multi-Agent 协作

## 原理、动机与图

Multi-Agent 将任务拆给不同角色，但并行不自动产生独立判断：角色可能共享同一错误信息，也会增加调用、状态合并与费用。需要明确定义角色输入输出、共同预算、调度、失败策略、事件轨迹和独立 Validator，才能判断协作是否比单 Agent 更有价值。

![Supervisor 调度与共享硬约束](../diagrams/15-multi-agent.png)

## VoyageMind 的执行流程

项目提供 sequential specialists、supervisor workers、parallel research workers 等 pattern。每个 worker 使用 typed contract 和受限工具；共享预算计数工具、Agent、Supervisor、模型调用和 context。Supervisor Dispatch 可选择 worker；完成后合并候选，交给 OR-Tools 与独立校验。产品 API 已按 strategy 转发这些图。

源码：`backend/app/agent/multi_agent.py`、`backend/app/api/services.py`、`backend/app/api/schemas.py`、`backend/tests/test_multi_agent.py`。

## 代码导读

阅读 `AgentContract`、`SharedExecutionBudget`、`_supervisor_graph` 与 `_parallel_graph`。checkpoint state 使用 JSON 兼容的 solver config 和 `budget_snapshot`，不是 Python 锁。`_tracked_node` 将节点开始、完成、工具摘要和状态写进事件。

## 零费用 Lab

运行 `uv run pytest -q tests/test_multi_agent.py tests/test_agent_runtime.py -k "multi or supervisor or parallel"`。用 Fixture 对 sequential、supervisor、parallel 三种 pattern 执行同一个合成 TripRequest，比较 worker 数和共享 budget；不要使用 live Gate E runner。

## 证据、失败与适用范围

此前 Gate E 的唯一新 Supervisor 案例在两个模型调用后发生 RuntimeError；原始输出未完整保留，之后按预注册停止规则未重放。新离线控制流有回归测试，但当前 live 多 Agent 结果仍是 PARTIAL。Multi-Agent 适合职责边界可验证的并行检索，不适合把多个同质模型答案直接投票当作独立证据。

**参考**：[Multi-Agent debate](https://arxiv.org/abs/2305.14325)、[LangGraph subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)。
