# 第 9 章　Plan-and-Execute

## 原理、动机与图

Plan-and-Execute 先产生一组有依赖关系的步骤，再逐个执行，并以结果更新计划。它使工作顺序和缺失依赖更容易检查；如果初始计划基于错误假设，整条路径仍会失效，因此需要观察驱动的有限修订、步骤状态和独立验证。

![先计划、逐步执行、有限改计划](../diagrams/09-plan-execute.png)

## VoyageMind 的执行流程

`PLAN_AND_EXECUTE` 生成结构化 `ExecutionPlanProposal`，校验 step ID 和依赖关系，再按拓扑顺序调用只读工具。每一步记录 pending/running/succeeded/failed；观察返回后最多一次重算剩余计划。最终仍进入候选解析和 itinerary validation。

源码：`backend/app/agent/plan_schemas.py`、`backend/app/agent/provider.py` 中的 `propose_live_execution_plan`、`backend/app/agent/runtime.py`。

## 代码导读

看计划 schema 的依赖字段与 runtime 的 plan execution 节点。与 ReAct 对照：Plan-and-Execute 更早承诺顺序；ReAct 每轮重新选择动作。两者使用相同工具 registry 与成本边界，比较时应固定 dataset、Provider、模型、最大调用数和验证规则。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_runtime.py -k "plan or dependency"`。尝试构造未知依赖、重复 step ID 和循环依赖，查看它们在哪一层被拒绝；再让一步返回失败观察，检查后续剩余步骤的状态。

## 证据、失败与适用范围

Plan-and-Execute 与 ReAct 的真实模型对照已记录在 Gate C 的 V1/V2 结果与修订协议中，但公开样本与小样本不足以推出普遍胜负。长任务且依赖稳定时，此模式更易审计；实时环境变化频繁、下一动作强依赖即时反馈时，完整预计划可能过早过时。

**参考**：[Plan-and-Solve Prompting](https://arxiv.org/abs/2305.04091)、[ReAct 论文](https://arxiv.org/abs/2210.03629)。
