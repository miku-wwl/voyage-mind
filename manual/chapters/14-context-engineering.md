# 第 14 章　Context Engineering

## 原理、动机与图

Context Engineering 是选择、排序、压缩与标注模型当前任务上下文的过程。目标不是“把最多文本塞进去”，而是在 token 预算内保留硬约束、可信来源、未完成工作、用户偏好和最新观察。任何压缩都可能丢失关键事实，因此需测量保真率和预算超限行为。

![上下文预算下的筛选与组织](../diagrams/14-context.png)

## VoyageMind 的执行流程

`ContextPreviewRequest` 汇集当前请求、消息、工具结果、计划、权限、source 与 task state；预览 API 支持 FULL_HISTORY、SLIDING_WINDOW、RELEVANT_MEMORY_RETRIEVAL、STRUCTURED_COMPRESSION。内容通过 `token_budget` 限制；预算不足时抛出 `ContextBudgetExceeded`，而不是悄悄截断。当前规划 Runtime 尚未自动消费这个 preview 对象。

源码：`backend/app/memory/schemas.py`、`backend/app/memory/context.py`、`backend/app/memory/evaluation.py`、`backend/app/api/router.py`。

## 代码导读

跟进 `ContextPreviewRequest` 到 context preview 函数，比较四种策略如何处理 messages、tool results 与 memory。`approx_context_tokens_char_over_4` 是近似量，不是 tokenizer 的精确 token 计数；生产模型上下文仍须以 Provider 实际 tokenizer/usage 校准。

## 零费用 Lab

运行 `uv run pytest -q tests/test_memory_context.py`，改变 `token_budget` 与 `window_size`，比较输出保留字段、近似 token 数和超限异常。Lab 不调用 embedding API 或聊天模型。

## 证据、失败与适用范围

记忆/上下文离线诊断共 24 个条件结果，使用 3 个合成场景重复组合；不能据此宣称生成回答质量更好。结构化上下文适合约束和状态明确的任务；开放式文本摘要可能遗失否定词、单位和来源，未经过验证的摘要不能作为事实数据库。

**参考**：[Lost in the Middle](https://arxiv.org/abs/2307.03172)、[RAG](https://arxiv.org/abs/2005.11401)。
