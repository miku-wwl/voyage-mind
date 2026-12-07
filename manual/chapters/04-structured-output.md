# 第 4 章　结构化输出与类型边界

## 原理、动机与图

模型文本只是候选数据。结构化输出要求它符合协议、字段类型与业务约束。验证有三层：JSON/供应商 schema 合法、Pydantic 类型合法、独立业务校验通过。第一层成功不代表行程可行。

![模型候选的三道校验](../diagrams/04-structured-validation.png)

## VoyageMind 的执行流程

`TripRequest` 先校验用户请求；LLM candidate/plan schema 解析候选；Provider 层修复特定 schema 元数据并处理拒答；Planner 生成 itinerary；`validate_itinerary` 独立检查日期、预算、驾驶时长、地点排除与必访地点。失败不会被 JSON decode 成功掩盖。

源码：`backend/app/domain/schemas.py`、`backend/app/agent/plan_schemas.py`、`backend/app/agent/provider.py`、`backend/app/planning/optimizer.py`。

## 代码导读

重点看 `CandidateProposal`、`ExecutionPlanProposal` 和 `StructuredPlanOutputError`。Provider 清洗/归一化响应只处理供应商格式差异；真正的旅行约束由 Planner 与独立 Validator 负责。拒答标志和隐藏 reasoning 不应作为旅行字段返回给用户。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_runtime.py tests/test_research_architecture.py -k "schema or structured or validation"`。将一个字段改为错误类型的测试输入，观察它在 schema 层还是业务层失败，再还原代码。

## 证据、失败与适用范围

结构化 schema 的 Provider 合约有离线测试；真实模型偶尔仍会拒绝 schema、漏填语义或输出合法但不合理的值。Schema 适用于确定 API 边界，不适合独自表达“安全路线”“景点开放”等不断变化的事实；这些必须结合可信来源与时间信息。

**参考**：[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/)、[JSON Schema](https://json-schema.org/learn/getting-started-step-by-step)。
