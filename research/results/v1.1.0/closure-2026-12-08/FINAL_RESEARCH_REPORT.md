# VoyageMind Final Research & Product Closure

**日期：**2026-12-08（Pacific/Auckland）  
**基线：**最新 `main` `165178fefa16e2f748926755ae39dc338dc28f6a`<br>
**工程检查点：**`6cc77496e728b0b5ef071fef149226c5a25acfa2`<br>
**结论：**`PARTIAL_GO`  
**v2.0.0 发布：**`NOT_RELEASED`

## 执行摘要

这次收口补上了累计预算账本、响应证据哈希、操作幂等键、防止失败后自动重放、历史成本导入和统一证据清单。隔离 PostgreSQL 上的完整后端回归、静态检查、前端检查、Chromium 产品流程及 API 重启后持久性验证均通过；前后端 Docker 镜像本地构建成功。

没有发出新的 DeepSeek completion：只经 API 检查模型列表和余额，余额没有满足最小登记实验预算的两倍缓冲。AWS 也没有新调用。我们执行了三组 CPU-only 策略实验，但公开开发集上四个比较器全部选择现有确定性求解器，未观察到相对改进。没有打开 held-out 数据、没有进行 DSPy 优化、没有训练模型权重，也没有把 Docker 镜像推到未验证权限的仓库。

因此，工程局部验收可以通过，研究和产品总体仍为 `PARTIAL_GO`。这份报告不表示 v2.0.0 已完成或发布。

## 研究门结果

| 阶段 | 状态 | 结果和边界 |
| --- | --- | --- |
| A：真实模型工具调用 | 历史 DeepSeek Gate A v2 通过；AWS `NO_GO` | 历史 5 项登记检查保留。此次 DeepSeek 仅做只读 API 预检，未发 completion；AWS 未调用。 |
| B：Direct LLM vs Hybrid | 有界合成试点完成 | 6 个任务、24 个最终实验臂中 20 个通过；小样本描述性证据。 |
| C：ReAct vs Plan-and-Execute | 部分受控证据 | 修正版比较中各 6/6 成功；早期协议偏差保留，不能推出一般优越性。 |
| D：Reflection | 部分 seeded-repair 试点 | 两个预设错误案例均一轮修复；未估计自然错误率或额外反思轮次收益。 |
| E：Memory & Multi-Agent | `PARTIAL_STOPPED` | Memory 与部分 multi-agent 案例成功，但 supervisor 失败且登记案例已耗尽；不重放已暴露案例。 |
| F：DSPy / GEPA | `NOT_EXECUTED` | 未发优化请求、未产生候选提示。预算余额的 2× 预检门槛未满足，Gate E 前置条件也未完整通过。 |
| G：Agent Lightning / 策略学习 | 仅离线部分通过 | 既有本地 rollout/event 集成通过但没有模型训练轨迹。本轮 LinUCB 三组 seed 是纯 CPU 模拟研究，不是 Agent Lightning 训练。 |

## 本轮 CPU 策略实验

按已登记协议，在 `planning-research-v2` 的公开 TRAIN 与 DEVELOPMENT 数据上各跑三个 seed，共 78 次 TRAIN 执行；实际产生 20 个训练探索决策。每个 seed 的 DEVELOPMENT 数据未参与拟合。四个 development 比较器在各自 78 个评估行上都选择确定性 OR-Tools 策略，成功率与平均奖励均为 `1.0`，模拟 pseudo-regret 为 `0.0`。

结果支持的结论是：在当前可见模拟集上，各 router 未优于直接确定性执行。该 DEVELOPMENT 集曾公开，不是盲测；结果没有提升线上产品策略。

## 工程与安全验收

- 后端：Ruff、Mypy 通过；完整回归 **217 passed**。预算迁移与历史账本导入只在专用 closure PostgreSQL 数据库验证。
- 前端：ESLint、Vitest **76 passed**、生产构建通过；Chromium E2E 流程及 API 重启持久性通过，保留 21 张截图。
- 依赖审计：锁定 Python 依赖 `pip-audit` 与 npm 官方 registry audit 均报告无已知漏洞。
- 研究证据：统一清单覆盖 123 个资源、0 个本地 Markdown 断链、45 个 source commit 引用有效、21 个数据集哈希匹配来源资产；保留并标记 2 项历史 checksum mismatch。
- GitHub 验收：PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10) 头部 `6cc77496e728b0b5ef071fef149226c5a25acfa2` 的强制 CI 全部通过，包含 PostgreSQL 集成、浏览器重启持久性、历史 Gitleaks 扫描，以及前后端 Trivy `HIGH,CRITICAL` 镜像门（运行 [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539)）。GitGuardian 检查通过。
- 容器：本地构建与 CI 运行时验证通过；Trivy 对本次前后端镜像的 `HIGH,CRITICAL` 阻断门通过。没有本机 Gitleaks/Trivy/Grype/Syft；v0.5 的 8 项低危发现仍只是历史结果。未推送镜像，Docker Hub 权限未核实。
- 前端构建有 MapLibre 约 1.1 MB minified chunk 警告；不阻止构建，但后续可做代码拆分。
- 视觉 QA：桌面/手机截图未见阻断布局问题；小屏研究比较表仍需要横向滚动。
- 研究候选已发布到 GitHub PR #10 且强制 CI 通过，但 PR 仍开放、未合并；因此只记为可审阅候选，不记为 main 发布或 v2.0.0 发布。

## 累计预算与授权边界

DeepSeek 历史累计估算为 **USD 0.212263**（218 次调用；476,555 输入 token；57,661 输出 token），在原有 USD 1 授权估算上限内，保守余量 USD 0.787737。预检模型可用，但只读余额没有满足最小登记实验 cap USD 0.0018 的 USD 0.0036 双倍缓冲；因此本次 completion 请求数和新增模型费用均为零。没有输出余额数值、访问 Workbench/控制台、充值或改账户设置。

AWS 历史保守新增估算 USD 0.051583，其中 USD 0.011583 仍属 unknown；相对 USD 4 运维 cap 余量 USD 3.948417，USD 1 预留未动。最终账单仍 `PENDING`，此次无新 AWS 调用。未使用付费旅行服务、预订、付款、GPU/云训练、持久云资源或镜像发布。

## 发布决定与后续门槛

**不发布 v2.0.0。** 当前工作是可复现且 CI 验收通过的 `PARTIAL_GO` 研究候选。恢复发布评估前至少需要：完成 Gate E 后续授权设计（不能重用旧 case）、DeepSeek API 余额预检满足预算双倍缓冲且累计估算低于授权 cap、获得独立盲测证据、完成 live travel itinerary integration，并确认 Docker Hub 发布权限。PR #10 的强制 CI、Secret scan 与本次 Trivy 高危/严重级扫描已通过。Agent Lightning 权重训练若仍被要求，必须另行具备 GPU 和明确授权。

逐项证据见 [`RESEARCH_INDEX.md`](RESEARCH_INDEX.md)、[`FINAL_ACCEPTANCE.json`](FINAL_ACCEPTANCE.json) 与 [`COST_RECONCILIATION.json`](COST_RECONCILIATION.json)。
