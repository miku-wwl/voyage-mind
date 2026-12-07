# 第 2 章　LangGraph 架构与持久化

## 原理、动机与图

LangGraph 把有状态工作流建成节点、边和条件分支。检查点让一次执行能从已保存状态恢复；持久化不是自动恢复服务，调用方仍需明确的 Run 状态机、取消语义、重试边界与运维调度。

![API、Graph 与持久化边界](../diagrams/02-graph-persistence.png)

## VoyageMind 的执行流程

FastAPI 把 Run UUID 同时作为 LangGraph `thread_id`；生产运行用 PostgresSaver，测试可用 MemorySaver。节点产生 AgentEvent，单独的 checkpoint 保存 graph state，业务行保存旅行与最终结果。取消在图边界转换为 interrupt；用户调用 resume 后恢复已有 thread。

源码：`backend/app/agent/runtime.py`、`backend/app/api/services.py`、`backend/app/persistence/models.py`、`backend/migrations/env.py`。

## 代码导读

追踪 `run_agent_task → run_graph → graph.invoke`，观察 `run_id` 如何成为持久化 thread。多智能体运行还把共享预算快照序列化到 graph state，避免将 Python 锁对象塞进检查点。`resume` 需要原来的 checkpointer 和 thread ID；没有它们时显式报错。

## 零费用 Lab

`uv run pytest -q tests/test_agent_runtime.py tests/test_postgres_integration.py`（后者需专用测试 PostgreSQL）。观察测试中断后读取的 Run 状态和恢复后的 thread。不要把生产数据库配置为测试 URL。

## 证据、失败与适用范围

本机 PostgreSQL checkpoint 中断/恢复与浏览器/API 重启持久化曾在候选验收中通过；该证据需与本轮当前 SHA 区分。当前应用仍是单进程背景任务，没有分布式队列、租约或崩溃自动恢复器。此结构适合本机研究及单实例原型；多实例生产需要任务队列、幂等调度、数据库高可用与 worker 协调。

**参考**：[LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)。
