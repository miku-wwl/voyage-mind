# 第 6 章　可靠性、预算与恢复

## 原理、动机与图

远程模型调用可能超时、响应丢失或在服务端成功后客户端断线。若自动重试，会产生重复调用和重复计费。可靠调用需要在请求前预留上限，在响应后结算；无法确定是否计费时，保留 UNKNOWN，不能释放预留。业务幂等、费用幂等与 graph 恢复是三个不同问题。

![请求从预算预留到证据结算](../diagrams/06-reliability-ledger.png)

## VoyageMind 的执行流程

`budget.py` 以数据库行锁串行化累计预算，检查项目、Run、Batch 三层上限，并为每次调用建立 operation key。响应后写脱敏 response evidence 与 canonical digest，settle tokens/cost；异常则按“确定未发送”或“结果未知”分流。每次 live reservation 前也会验证 campaign 的 usage-ledger hash chain；完整性无法验证就不创建 reservation、不调用模型。

源码：`backend/app/agent/budget.py`、`backend/app/agent/usage_ledger.py`、`backend/app/persistence/models.py`、`backend/app/api/services.py`。

## 代码导读

阅读 `reserve_model_call → settle_model_call` 与 `mark_model_call_unknown`。查看数据库字段中的 `operation_key`、`reserved_cost_usd` 和 `unknown_cost_usd`；任何 Run 恢复时未结的 reservation 会转成 UNKNOWN，因而不会悄悄允许下一次付费调用。

## 零费用 Lab

运行 `uv run pytest -q tests/test_model_budget.py tests/test_postgres_integration.py`（PostgreSQL 测试必须指向专用测试容器）。检查并发预留测试：两个事务不能都消费同一段剩余预算。不要调用 LIVE_MODEL 来制造失败。

## 证据、失败与适用范围

本轮最终在新建专用 PostgreSQL 测试库 `voyagemind_closure_test_20261208e` 运行 237 项后端回归并全部通过（源码 `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139`），其中包含账本损坏时拒绝 reservation 的用例。现有旧研究库的 DeepSeek/AWS 汇总仍为 USD 0.212263 与 USD 0.040000 + USD 0.011583 UNKNOWN，但旧事件 digest 不符合当前 verifier；它没有被改写，也不用于新调用。干净专用库从已校验历史清单重放后，账本链通过验证。DeepSeek 的估算不是供应商账单；AWS 的 USD 0.011583 未知用量仍阻止 Bedrock 请求。该治理适合有硬费用边界的 API 研究，不替代供应商账单。

**参考**：[PostgreSQL 事务隔离](https://www.postgresql.org/docs/current/transaction-iso.html)、[HTTP 幂等方法](https://www.rfc-editor.org/rfc/rfc9110.html#name-idempotent-methods)。
