# VoyageMind 中文源码学习路线

面向会读 Python 和 TypeScript 的学习者。先运行默认 Fixture，创建 Auckland → Rotorua 行程，在浏览器读完一次修订、事件和评估，再按表沿源码追踪。练习使用独立开发数据库和零付费设置。

读完执行生命周期后，按[进阶可靠性实验](learning/DURABLE_EXECUTION_LABS_CN.md)验证持久队列、租约、卡死处理、Checkpoint、预算和端到端延迟。对应的启动、排障与回滚命令见[运维手册](OPERATIONS.md)。

| 顺序和概念 | 源码与数据流 | 常见故障与动手练习 |
|---|---|---|
| 1 产品架构 | [应用入口](../backend/app/main.py) 组合 FastAPI 路由、后台 worker 和观测。[架构图](ARCHITECTURE.md) 标出 JSON、SSE 和数据库边界。 | 分别预测 API 请求返回和工作完成的时点。用浏览器 Network 对比 POST 202 和后续事件。 |
| 2 FastAPI 与修订 | [trips.py](../backend/app/api/trips.py) 中的 `create_trip`、`plan_trip` 与 `replan_trip` 将请求转成行程、修订和运行。 | 修改预算后检查修订号。解释保存新修订与立即覆盖当前行程之间的事务差异。 |
| 3 PostgreSQL 持久化 | [models.py](../backend/app/persistence/models.py) 定义 Trip、Revision、Run 和证据记录。[持久化测试](../backend/tests/test_postgres_integration.py) 按 ID 回读。 | 找出新修订先完成、旧任务后返回时的写入条件。预测旧任务的终态以及保留的行程。 |
| 4 LangGraph 执行 | [runtime.py](../backend/app/agent/runtime.py) 中的 `build_graph`、`run_graph` 连接图、状态、checkpoint 和事件。 | 在 Fixture 中跟踪一次 validate 失败。用事件说明哪个节点决定重试，哪个节点持久化终态。 |
| 5 Tool Calling | [provider.py](../backend/app/agent/provider.py) 解析调用，[registry.py](../backend/app/tools/registry.py) 提供工具。输入验证后，结构化结果进入图观察。 | 代入一个缺失城市字段的工具输入，先预测错误边界，再对照 [运行时测试](../backend/tests/test_agent_runtime.py)。 |
| 6 规划与求解 | [optimizer.py](../backend/app/planning/optimizer.py) 的 `optimize_itinerary` 生成候选，`validate_itinerary` 独立检查约束。 | 把每日车程上限降到低于可行线路所需时间。区分不可行、缺少信息和费用估算。 |
| 7 Memory 与 Context | [context.py](../backend/app/memory/context.py) 合并当前请求、确认偏好和相关历史。过期偏好不参与有效上下文。 | 设置公交偏好，提交明确自驾请求，检查哪个值成为有效约束。[记忆指南](research/RESEARCH_INDEX.md) |
| 8 Multi-Agent | [multi_agent.py](../backend/app/agent/multi_agent.py) 在共享调用上限内协调专家，候选仍经过求解器和验证器。 | 对照 [多 Agent 测试](../backend/tests/test_multi_agent.py)，解释为什么增加并行 worker 会改变调用数量和预算。 |
| 9 评价 | [evaluation/execution.py](../backend/app/evaluation/execution.py) 绑定数据集、分割和执行指标，结果随终态入库。 | 运行离线评估并导出 JSON。检查数据集哈希和分割名称，避免把案例数当成模型请求数。 |
| 10 预算与持久执行 | [budget.py](../backend/app/agent/budget.py) 预留费用，[lifecycle.py](../backend/app/execution/lifecycle.py) 领取、续租与对账前隔离。 | 阅读 [强杀回归](../backend/tests/test_durable_crash.py)，预测 queued、已领取未开始、执行中三条记录如何恢复。解释为何未知费用仍占额度。 |
| 11 策略与模型学习 | [CPU 学习入口](advanced-agent-learning/README.md) 包含 bandit 与手写 TinyLM。新 [封存语法实验](advanced-agent-learning/supplement/README.md) 使用另外一套分割。 | 逐项比较训练损失、封存损失和 unigram 基线。解释窗口无重叠仍可能在新语法上退化。 |

## 旧版教材的位置变化

Masterclass 和 Advanced Learning 的发布附件固定在原始版本。旧版的 `backend/app/api/router.py` 路由实现现分布在 [trips](../backend/app/api/trips.py)、[runs](../backend/app/api/runs.py)、[evaluations](../backend/app/api/evaluations.py)、[workspace](../backend/app/api/workspace.py) 和 [memory](../backend/app/api/memory.py)。规划执行主函数迁至 [execution/planning.py](../backend/app/execution/planning.py)，评估迁至 [evaluation/execution.py](../backend/app/evaluation/execution.py)。历史 runner 的兼容导入仍在 [api/services.py](../backend/app/api/services.py)。

查历史实验记录时，先读 [研究索引](research/RESEARCH_INDEX.md)，再用 [恢复命令](learning/MANIFEST_SCOPE.md) 将原始字节取到独立目录。原版教材中列出的历史路径可在固定 Tag Checkout 中按原步骤阅读。 [Masterclass Edition](https://github.com/miku-wwl/voyage-mind/releases/tag/masterclass-v1.0.0) · [Advanced Learning Edition](https://github.com/miku-wwl/voyage-mind/releases/tag/advanced-learning-v1.0.0)
