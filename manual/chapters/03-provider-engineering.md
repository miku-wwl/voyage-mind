# 第 3 章　模型 Provider 工程

## 原理、动机与图

不同模型供应商共享“消息 + 工具 + 响应”的概念，却不共享完全相同的字段、工具协议、结构化输出和费用语义。Adapter 应转换具体协议并暴露能力差异，不能只更换 Base URL 就假定请求兼容。

![Provider Adapter 与预算账本](../diagrams/03-provider-adapter.png)

## VoyageMind 的执行流程

`Settings` 解析 Fixture、DeepSeek API、OpenAI-compatible、Bedrock 或 Local Provider 配置；`provider.py` 构造具体模型、捕获 request ID、提取 usage、整理结构化响应。调用前 `budget.py` 先预留费用，成功后结算并保存脱敏响应证据；无法核实结果时保留 UNKNOWN。

源码：`backend/app/config/settings.py`、`backend/app/agent/provider.py`、`backend/app/agent/budget.py`、`backend/app/agent/usage_ledger.py`。

## 代码导读

阅读 `live_model`、`invoke_live_agent`、`invoke_live_structured`，对照 `Settings` 里的模型 Provider 分支。Bedrock 的 Nova 工具和 schema 会走专用转换函数，不将 Chat Completions 请求体直接塞入 Converse API。Adapter 不读取或返回密钥。

## 零费用 Lab

在 `backend/` 运行 `uv run pytest -q tests/test_research_architecture.py tests/test_travel_providers.py`。测试使用 mock 响应，不发真实 Provider 请求。记录每种 Provider 的“能力已实现”和“真实模型已验证”差别。

## 证据、失败与适用范围

历史研究记录了 DeepSeek 的真实 Gate A/B/C/D 请求；本轮新增的 DSPy 执行仍必须经过 API 官方模型列表、余额和 ledger 预检。Bedrock 历史 Converse 请求曾有 ValidationException，且未知用量约 USD 0.011583 未结清，故本轮禁止新调用。Provider adapter 适合多供应商适配；若供应商语义不等价，结果只能分开报告。

**参考**：[DeepSeek API 文档](https://api-docs.deepseek.com/)、[Amazon Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html)、[LangChain Chat Models](https://docs.langchain.com/oss/python/integrations/chat)。
