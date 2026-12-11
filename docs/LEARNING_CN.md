# VoyageMind 中文源码学习路线

先从零费用 Fixture 模式运行一次行程，再按数据流读源码。每一步都可以回到浏览器、PostgreSQL 记录和对应测试验证自己的理解。

## 推荐顺序

| 顺序 | 概念与源码入口 | 学习时观察什么 |
|---|---|---|
| 1 | 产品入口：[FastAPI 应用](../backend/app/main.py)、[前端路由](../frontend/src/routes) | 请求如何进入 API，页面如何恢复 Trip 与 Run 状态。 |
| 2 | 行程与修订：[Trip API](../backend/app/api/trips.py)、[持久化模型](../backend/app/persistence/models.py) | 创建、规划和重规划如何生成独立 Revision。 |
| 3 | PostgreSQL：[迁移目录](../backend/migrations/versions)、[数据库集成测试](../backend/tests/test_postgres_integration.py) | 哪些事务负责保存行程、事件、Checkpoint 和预算。 |
| 4 | Agent Loop：[LangGraph runtime](../backend/app/agent/runtime.py)、[执行生命周期](../backend/app/execution) | 节点、运行状态、租约与执行者 fencing 如何配合。 |
| 5 | Tool Calling：[provider](../backend/app/agent/provider.py)、[工具注册表](../backend/app/tools/registry.py) | 参数校验、工具调用记录和来源信息如何进入 State。 |
| 6 | Planning：[OR-Tools optimizer](../backend/app/planning/optimizer.py) | 候选路线如何经过独立硬约束验证。 |
| 7 | Memory 与 Context：[context builder](../backend/app/memory/context.py)、[Memory API](../backend/app/api/memory.py) | 当前约束、确认过的偏好和检索结果如何组合。 |
| 8 | Multi-Agent：[multi-agent runtime](../backend/app/agent/multi_agent.py) | 专家策略如何共享调用预算，结果为何仍须求解器验证。 |
| 9 | Evaluation：[evaluation execution](../backend/app/evaluation/execution.py)、[数据集](../backend/app/evaluation/datasets) | 版本化数据、分割、指标和结果持久化。 |
| 10 | 预算与恢复：[budget ledger](../backend/app/agent/budget.py)、[crash tests](../backend/tests/test_durable_crash.py) | 为什么未知外部调用费用继续占用预算，以及重启后怎样恢复状态。 |
| 11 | 研究边界：[研究结论](RESEARCH.md)、[历史资产恢复](ARCHIVE.md) | 区分实证结论、模拟结果、不可估计结果和未执行项目。 |

## 六个可靠性实验

这些实验复用当前 PostgreSQL 测试，不维护另一套演示实现。需要 Docker；命令使用隔离的临时数据库、Fixture provider 和零模型预算。

1. python tools/voyagemind.py lab queue — 并发领取、排队和取消竞态。
2. python tools/voyagemind.py lab lease — 租约过期、attempt identity 和旧 worker fencing。
3. python tools/voyagemind.py lab hang — 卡住工具/求解器与 API 强杀后的清理和恢复。
4. python tools/voyagemind.py lab checkpoint — Checkpoint 所有权和持久化。
5. python tools/voyagemind.py lab budget — 预留、响应证据与未知费用保护。
6. python tools/voyagemind.py benchmark http://127.0.0.1:4173 ./fixture-latency.json --count 100 — 在独立 Fixture 服务上区分排队、执行和事件传播延迟。

## 历史教材与代码

[Masterclass v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0) 和 [Advanced Learning v1.0.0](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0) 是原版教材，不在当前产品目录内重建。教材提到的历史路径可在精确的 v2.2.0 Checkout 中按原位置阅读。如何恢复单文件或整套工作树见 [Archive](ARCHIVE.md)。

DSPy 优化、CPU LinUCB、TinyLM 权重、训练轨迹和失败结果按原始版本保存。本路线不重新运行这些历史实验。
