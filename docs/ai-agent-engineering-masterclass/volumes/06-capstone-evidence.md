# Volume VI — Capstone and Evidence Review

> 串起完整产品路径，并在证据层面解释系统做到了什么、没有做到什么，以及为什么应冻结当前范围。

# Chapter 23 — End-to-End Product Architecture

![从浏览器请求到持久行程的端到端架构](../../../manual/diagrams/22-end-to-end-product.svg)

VoyageMind 由前端、API、Agent Runtime、工具证据、约束 solver、独立 validator 和 PostgreSQL 持久化组成。业务路径是：用户创建 TripRequest → API 验证并保存 → 规划请求创建 AgentRun → service 调用 LangGraph → graph 产出候选 → deterministic optimizer 求解 → validator 复核 → service 更新 trip/revision/run → SSE 推送状态 → 前端显示 itinerary、来源与限制。

前端负责输入与呈现；domain schema 负责类型边界；runtime 控制 action/state；tools 返回 evidence；solver 处理结构化约束；validator 检查已实现规则；数据库保留产品状态和历史。模型能提出候选，但不能越过 hard constraint。SSE 是进度视图，不是唯一 durable source。

从 backend/app/main.py、api/router.py、api/services.py、agent/runtime.py、planning/optimizer.py、persistence/models.py，接着读 frontend/src/features/voyage/api.ts 与新行程、详情、活动页面。使用 SOURCE_CODE_ATLAS.md 的 Chain A 走读一个 fixture 请求，标注事务边界、失败状态和持久化 owner。

Capstone 练习：修改约束前写出可验收属性。它应同时在 API schema、optimizer 与独立 validator 中有一致语义，并有测试和 evaluator 覆盖。本文不授权增加新的旅行功能。

### 从浏览器到持久行程：一条真实产品路径

创建旅行与运行agent是两个请求边界。前端表单把日期、预算和偏好送给 FastAPI；router.create_trip 校验并建立 Trip/首个 revision；plan_trip 创建 AgentRun 并交给服务层后台执行；服务层调用 graph，再将候选、validator 结果和 event 写入数据库。前端通过 API/SSE 读取已保存行程和事件。模型或图状态不是数据库业务对象的替代品。

源码图谱的四条链应按代码跳转：A 在 router.py 的 create_trip/plan_trip 与 services.py 的 run_agent_task；B 从 provider → budget reservation → provider invocation → usage settlement → evidence SHA；C 从 memory preview → multiagent role graphs → shared budget → deterministic optimizer → validation；D 从 registered protocol → runner → evaluator → trajectory/reward → 训练分割政策。每条链都标出失效点和数据责任。

发布应用版本的 v2.0.0 source/tag/main SHA 为 78c1bb2f0093e4fb74411adb1cee2bfa43552d10，exact main CI run 48167811907。产品使用 Fixture 默认模式，Docker Hub 发布镜像按 registry digest pin，PostgreSQL 保存持久状态。产品不是商业旅行下单系统；自动行程仍需用户自行核实现实条件。

**拓扑实验：**Lab 01 复用既有 Compose、PostgreSQL 与 Chromium acceptance，不重建现有用户Volume。可从浏览器开发者网络面板追踪 POST /api/trips → POST /plan → GET events；只查看请求和状态，不复制认证 cookie。

**面试展示：**用5分钟依次讲API边界、graph state、工具/solver/validator、数据库与SSE、成本控制和研究证据。展示真实权衡：高质量行为不由多Agent数量保证，硬约束边界也不能只靠prompt。

**官方参考：**[FastAPI application guide](https://fastapi.tiangolo.com/tutorial/) · [PostgreSQL documentation](https://www.postgresql.org/docs/current/) · [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)

# Chapter 24 — Production Reliability and Reproducibility

![预算预留、结算与未知费用账本](../../../manual/diagrams/06-reliability-ledger.png)

可复现研究包至少有 frozen source SHA、dataset/protocol/evaluator hashes、运行参数、模型证据、usage ledger、原始结果、known failures、manifest 与版本关系。Windows CRLF 与 Git blob 哈希需说明；本地文件存在不证明远端资产字节相同。

VoyageMind final manifest 有 269 项研究资产，远端路径存在；历史 checksum 52/54 可验证，另两项原始字节未恢复。不得用当前哈希覆盖历史参考。Source commit、精确 main CI、Release 附件 SHA 与 Docker Registry digest 是分别对应源码、CI、附件和容器身份的证据。

稳定产品范围在 v2.0.0 已完成；bounded agent research 在声明范围内完成。Original full research scope 仍 PARTIAL_GO：高级 Agent Lightning optimization、GPU LLM 权重训练、独立盲评与 AWS 最终账单均未完成。正向、负向、不可估计和未执行必须分别陈述。

最终练习：从一个公开研究结论追踪 protocol、dataset、runner、trajectory、metric、result、manifest 与 Release asset。标注 fresh execution、offline replay、recorded live evidence、simulation 或 not executed。不得把重放说成新实验，也不得把发布日期当成实验日期。

### Production Agent Engineering：把失败变成可核对状态

一次 live 模型调用先估算输入和最大输出成本，将 reservation 放在 run、batch 和 project campaign 的共享限额内；

当 usage 缺失时，settle_model_call 不释放这部分风险：

~~~~python
if usage is None:
    identity.status = "UNKNOWN"
    identity.failure_type = (failure_type or "ProviderUsageUnavailable")[:120]
    if run is not None:
        run.unknown_cost_usd += reservation
    batch.unknown_cost_usd += reservation
~~~~

实际代码同步追加 USAGE_UNKNOWN ledger event，并把 campaign reservation 转为 unknown。Idempotency、数据库锁和 hash chain负责不同问题；unknown status无法靠重试清除。源码：backend/app/agent/budget.py:361-395。成功拿到 usage 后结算；如果调用是否已计费无法确认，reservation转成UNKNOWN。数据库事务对账本行加锁，并验证 hash-linked ledger；idempotency key防止同一调用事件重复落账。UNKNOWN不是失败类型的别名，而是费用证据不充分的持久状态。

工程路径：读取budget.py的reserve_model_call，看 positive caps、pricing version、project reconciliation、unknown spend和ledger-chain检查；再读settle_model_call，看如何释放reservation、记录known usage或将其移入unknown；最后看response evidence hash如何指向脱敏后的持久证据。Provider request ID用于后续对账，不能把response body或api key写入日志。

生产可靠性还包括API超时、取消、数据库重启恢复、Idempotency、migration、健康检查、secret扫描、容器摘要和CI与实际源代码SHA对应。重试不得清除项目累计预算；旧事件不得改写；模型没有usage的超时不能假设无费用。安全扫描通过说明这轮检查按策略成功，并不能凭空证明过去的测试样例是供应商确认的无效凭据。

可复现研究要钉住应用Source SHA、Git Tree、dataset/protocol/answer-key SHA、锁文件、环境版本、runner命令、原始结果和评价器版本。两个历史文件的精确字节仍无法恢复，需保留原始差异；当前文件与其余证据校验匹配，不应把局限夸大为全部研究失效。

**Lab 16：**执行test_model_budget与test_usage_ledger，核对reserve/settle、idempotency与unknown状态；浏览器/API重启及PostgreSQL acceptance使用正式v2.0.0的既有证据，不删除他人volume或正式数据库。

**验收阅读：**docs/FINAL_DELIVERY.md 是产品导航；v2.0.0 Release 的digest-pinned compose才是正式registry部署入口，仓库root compose.release.yml保留v1.0.0兼容示例。读者应在独立checkout重建PDF和manifest，不把本地dirty输出称成公开release资产。

**官方参考：**[Docker Compose documentation](https://docs.docker.com/compose/) · [GitHub Actions](https://docs.github.com/actions) · [PostgreSQL transactions](https://www.postgresql.org/docs/current/tutorial-transactions.html)
