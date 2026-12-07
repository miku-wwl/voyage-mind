# 第 1 章　LLM Agent 基础

## 原理、动机与图

Agent 不是“模型多想几步”的同义词。工程上的 Agent 至少包含模型或策略、可持久化状态、受限动作集合、控制器、外部观察，以及判断停止或失败的规则。把步骤显式化，才可以追踪预算、取消任务、复现问题并独立检查输出。

![VoyageMind 的代理闭环](../diagrams/01-agent-loop.png)

## VoyageMind 的执行流程

请求先被 `TripRequest` 规范化，API 保存旅行和规划 Run；LangGraph 根据 Strategy 运行工具、候选生成与优化；独立 Validator 检查硬约束；最后把行程、费用估算和事件写入 PostgreSQL。Fixture 模式也走相同控制流，但决策是确定性的，不等同 LLM 推理。

源码：`backend/app/domain/schemas.py`、`backend/app/agent/runtime.py`、`backend/app/api/services.py`、`backend/app/planning/optimizer.py`。

## 代码导读

先看 `STRATEGY_REGISTRY`：它将策略是否要求模型、是否调用工具、是否使用求解器及当前配置就绪情况分开表达。`AgentState` 保存可观察的请求、消息、工具观察、候选、验证结果、重规划计数及状态。用户可见事件只给摘要，不保存隐藏推理文本。

## 零费用 Lab

在 `backend/` 执行 `uv run pytest -q tests/test_agent_runtime.py`，再阅读 `tests/test_agent_runtime.py` 中 Fixture 请求的事件序列。尝试指出哪一处决定“已完成”、哪一处证明结果满足硬约束；不启动 LIVE_MODEL。

## 证据、失败与适用范围

离线基线已通过独立的 OR-Tools 求解和校验路径。限制是当前参考数据仅覆盖少量新西兰地点，且许多住宿与交通价格是合成数据。用户给出的自由文本并不会自动变成已建模约束。Agent 适合处理多步骤、需调用工具且可定义检查规则的任务；不应拿它替代必须精确、实时且无误差的预订或安全决策。

**参考**：[LangGraph 概念](https://docs.langchain.com/oss/python/langgraph/overview)、[ReAct 论文](https://arxiv.org/abs/2210.03629)。
