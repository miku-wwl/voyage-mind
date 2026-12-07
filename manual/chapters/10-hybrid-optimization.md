# 第 10 章　LLM + OR-Tools 混合规划

## 原理、动机与图

语言模型擅长从模糊文本提出候选，但数值约束需要明确建模。Hybrid 将职责拆开：LLM 负责候选与证据，CP-SAT 在整数变量和显式约束上搜索，独立 Validator 再检查保存结果。求解器只对已编码的约束负责，不会自动理解所有旅行常识。

![候选、整数优化和独立检查](../diagrams/10-hybrid-solver.png)

## VoyageMind 的执行流程

LangGraph 收集地点与偏好候选；`optimize_itinerary` 将预算单位转换为整数小额，构造每日地点、过夜与路线变量，加入预算、驾驶、必访和排除约束；CP-SAT 返回 `OPTIMAL`、`FEASIBLE` 或失败状态；独立函数检查最终 itinerary。

源码：`backend/app/planning/optimizer.py`、`backend/app/agent/runtime.py`、`backend/app/agent/strategies.py`。

## 代码导读

阅读候选 city IDs 怎样进入 `optimize_itinerary`，再追踪 solver status 与 validation checks 如何被存储。CP-SAT 只接受整数约束；费率或距离缩放会影响模型，必须记录转换和单位。实时路线观察目前是 advisory，solver 仍使用模拟路程值。

## 零费用 Lab

运行 `uv run pytest -q tests/test_optimizer.py tests/test_agent_runtime.py`。修改本地请求中的预算或最大驾驶时长，确认解的可行性改变；测试后还原。不要对比本章的模拟货币值与外部报价。

## 证据、失败与适用范围

CP-SAT 与独立 Validator 的离线测试通过；Gate B 将 Direct 与 Hybrid 作为独立策略试验。模型候选不正确会缩小可行解空间；求解器也只能确保模型可行，不能确保坐标、开放时间或现实路况准确。混合方法适合数值硬约束明确的任务；不适用于缺少可靠数据却要求真实可行性的复杂跨国旅行。

**参考**：[OR-Tools CP-SAT](https://developers.google.com/optimization/cp/cp_solver)、[约束规划介绍](https://developers.google.com/optimization/cp)。
