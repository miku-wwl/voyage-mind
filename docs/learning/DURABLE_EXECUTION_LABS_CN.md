# VoyageMind 进阶可靠性实验

你会从一个已保存的旅行请求出发，判断任务什么时候可以重新领取、什么时候必须停止重试，以及哪些证据需要保留给运维和研究者。实验使用仓库的实际运行时和 PostgreSQL 回归测试。先按[开发说明](../DEVELOPMENT.md)安装锁定依赖，然后在仓库根目录运行。实验命令创建独立 PostgreSQL 容器，只在随机本地端口开放，模型模式固定为 Fixture。

## 1. 从队列到领取

API 事务把 `AgentRun`、当前 Trip Revision 和 `run.queued` 关联起来。调度器在另一事务中使用 `FOR UPDATE SKIP LOCKED` 取走最旧的可用任务，保存 claim 时间、执行代次和租约。数据库提交是这两个阶段的可观察分界。

```mermaid
sequenceDiagram
    participant A as FastAPI
    participant D as PostgreSQL
    participant W as 调度器
    participant C as 执行子进程
    A->>D: 提交 queued 和排队事件
    A-->>W: 发出本地唤醒提示
    W->>D: 锁定一条 queued 记录，增加 attempt
    D-->>W: 已提交 claim
    W->>C: 传递执行标识
    C->>D: 核对 attempt 后标记 execution_started
    C->>D: 结果、行程变更与终态事件一同提交
    D-->>A: SSE 查询读取已提交事件
```

图中两次提交之间允许 API 重启。下一次调度轮询仍能读取数据库中的队列。对同一 Trip Revision 同时提交两次时，Trip 行锁使两个请求返回同一个活跃 Run ID。先预测第二个请求等在哪一把锁上，再运行 `python tools/voyagemind.py lab queue` 对照断言。[领取实现](../../backend/app/execution/lifecycle.py) · [并发提交测试](../../backend/tests/test_postgres_integration.py)

## 2. 从租约到写入门禁

租约由 PostgreSQL 时钟确定。持有代次 1 的执行者只能更新仍处于 running、代次相同、租约与执行期限都未到达的记录。续租也检查旧租约仍有效。如果任务尚未开始，恢复流程可以再次排队，第二次领取产生代次 2。旧执行者即使恢复调度，也会在写锁检查阶段被拒绝。

运行 `python tools/voyagemind.py lab lease`。观察旧租约、第二次领取和结果写入的位置，解释为什么单独检查取消标记不足以阻止旧执行者覆盖结果。[租约及锁](../../backend/app/execution/lifecycle.py) · [故障验证](../../backend/tests/test_execution_watchdog.py)

## 3. 进程退出、工具卡死与并发槽位

一个仍存活的线程可以一直停在工具调用，旧线程模型仍可能为它续租。在当前实现中，两路规划和一路评估各有固定执行槽位。看门狗根据调用边界及整体期限决定终止执行者，确认子进程已退出后才归还槽位。父 API 被强制终止时，子进程在私有连接关闭后也退出，未提交工作由数据库回滚，后续节点再对账。

运行 `python tools/voyagemind.py lab hang`。记录工具与求解器的失败类别、评估的整体超时，以及随后正常行程的完成。检查测试的子进程 ID 断言，找出物理回收和数据库终态分别由什么证据证明。[看门狗](../../backend/app/execution/worker.py) · [强制退出验证](../../backend/tests/test_durable_crash.py)

## 4. Checkpoint 写入与明确恢复

`FencedPostgresSaver.put` 和 `put_writes` 各自在同一数据库事务内检查 AgentRun 代次后写入。事务结束前再次检查仍持有租约。Checkpoint 保留同一 Run ID 对应的图状态，元数据记下写入代次。取消后沿同一 Trip Revision 恢复时，新代次可以读取旧状态并继续写入。

运行 `python tools/voyagemind.py lab checkpoint`，查看固定 checkpoint ID 的待处理写入。尝试解释为什么只有事件和最终 Itinerary 受保护仍会留下 LangGraph 恢复错误。[写入事务](../../backend/app/execution/checkpoints.py) · [验证](../../backend/tests/test_execution_watchdog.py)

## 5. 外部调用与费用账本

产品发起真实模型请求前先提交额度 reservation，再验证该 reservation 和执行者的所有权。已识别的模型响应可以结算原来的调用。连接断开或执行进程退出时，可能只剩 reservation 和调用身份。维护端保留这笔占用，等待可确认的用量证据。一次已发出的请求可能在外部服务继续完成，数据库行锁无法撤回它。

运行 `python tools/voyagemind.py lab budget`。比较预留、未知占用和已结算金额。找到追加账本中的对应事件，解释进程重启为什么不能自行重发超时请求。[额度和响应证据](../../backend/app/agent/budget.py) · [真实 PostgreSQL 账本测试](../../backend/tests/test_postgres_integration.py)

## 6. 从 P95 找出延迟来源

在独立的 Fixture 堆栈中分别记录请求到排队、排队到 claim、执行和 SSE 传播。重复请求中保留慢样本，分别读冷启动、预热和稳定样本。P95 可以掩盖小比例极慢任务，再结合 P99、最大值和失败数判断。局部通知加速同进程的分派和状态推送，跨进程和通知丢失时仍有数据库轮询兜底。

```sh
python tools/voyagemind.py benchmark http://127.0.0.1:4173 ./fixture-latency.json --count 100
```

把 Phase 4 的端到端数据和 Agent Activity 的队列状态一起读。尝试区分排队延迟、求解延迟和事件传播延迟，再选择一项能被下一组等条件实验验证的优化。[基准脚本](../../backend/scripts/benchmark_runtime.py) · [运维手册](../OPERATIONS.md)
