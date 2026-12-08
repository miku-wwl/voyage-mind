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

V5 唯一案例保留为 Direct、Sequential 通过，Supervisor 在两次请求后失败、Parallel 被阻止；历史批次已曝光，不重放。新协议 V9–V11 用 6 个新鲜、静态/合成旅行任务比较四个策略：Direct 任务成功 4/6，Sequential、Supervisor 与 Parallel 各 6/6，四组硬约束违规均为 0。六项合并结果如下；美元数为 token 用量估算，不是供应商账单。

| 策略 | 成功 | 模型调用 | 估算成本 | 平均延迟 |
|---|---:|---:|---:|---:|
| Direct | 4/6 | 6 | USD 0.003494 | 1.4918 s |
| Sequential | 6/6 | 18 | USD 0.004796 | 3.2247 s |
| Supervisor | 6/6 | 48 | USD 0.016469 | 6.9255 s |
| Parallel | 6/6 | 18 | USD 0.004877 | 2.1833 s |

当前样本中 Parallel 的成功率与另外两种多 Agent 路径相同，调用较少、平均延迟较低；Supervisor 成本和延迟最高。样本仍然只有六个任务，且各臂可用工具和求解器能力并不完全相同，因此不能把差异完全归因于 Agent 数量，也不能据此证明一般意义上的优胜策略。模型共享证据时也不等于独立投票。

**参考**：[Multi-Agent debate](https://arxiv.org/abs/2305.14325)、[LangGraph subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)。
