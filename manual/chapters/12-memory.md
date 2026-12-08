# 第 12 章　持久记忆

## 原理、动机与图

记忆是跨请求保存的事实或经验，不等于把全部历史聊天塞回上下文。可用记录需要类型、来源、置信度、确认状态、有效期与关闭开关；检索时还要让当前用户明示约束优先于过期或推断偏好。

![记忆写入、筛选、检索与约束合并](../diagrams/12-memory.png)

## VoyageMind 的执行流程

项目定义 episodic/semantic/procedural 记忆，标注 `USER_EXPLICIT`、`USER_CONFIRMED`、`AGENT_INFERRED` 等来源。当前 API 支持记忆管理、上下文预览和评估；预览策略可以选择无记忆、结构化、词法、Embedding 或 Hybrid 检索。TripForm 会把已确认、未过期的长期偏好并入请求的 `confirmed_preferences`，且避免冲突值自动进入表单。上下文预览对象本身尚未自动注入模型消息。过期/禁用记录会被过滤，偏好不能越过当前明确的硬约束。

源码：`backend/app/memory/schemas.py`、`backend/app/memory/context.py`、`backend/app/memory/evaluation.py`、`backend/app/api/router.py`（memory routes）、`backend/app/persistence/models.py`。

## 代码导读

阅读 `MemoryCreate` 的 `extra="forbid"`、confidence 和 provenance 字段，再跟随 `retrieve_memories` 的 enabled/expires 检查、key canonicalization 和当前请求冲突过滤。前端只把用户确认的长期偏好快照送入 TripRequest；预览 API 和实时 Planner 集成是两个不同控制面。测试必须用专用库。

## 零费用 Lab

运行 `uv run pytest -q tests/test_memory_context.py`。创建或读取测试中的已过期记忆，再验证它不会进入上下文。实验只用合成 fixture。

## 证据、失败与适用范围

此前 Gate E 的真实 Memory/Multi-Agent 研究已用尽预注册案例，并在多智能体 Supervisor 分支部分停止；结果不支持完整对照。V10 的无提示线索任务保留了一个重要反例：结构化记忆、Hybrid 相关检索和 Hybrid 结构化压缩成功；词法与 Embedding 单独检索未找回相关记忆；Hybrid Full History 虽找回记忆却生成了失败答案。检索是否找到内容与任务是否因此变好必须分别计分。记忆可以延续明确偏好，但用户纠正、冲突、删除和过期规则必须优先。它适合重复任务，不适合储存未经确认的敏感推断或把沉默当同意。

**参考**：[Generative Agents](https://arxiv.org/abs/2304.03442)、[LangGraph memory](https://docs.langchain.com/oss/python/langgraph/add-memory)。
