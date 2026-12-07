# VoyageMind Final Research & Product Closure

**日期：**2026-12-08（Pacific/Auckland）  
**基线：**PR #10 已合并后的 `main` `8a8d18ced6f96445df1a832997555fc7fe633e2c`<br>
**本轮研究源码：**`99f1df02dbb0ef64bd0ed2c85a3bd629715a3139`（尚待新 PR/CI）<br>
**结论：**`PARTIAL_GO`  
**v2.0.0 发布：**`NOT_RELEASED`

## 执行摘要

PR #10 已按普通 merge 合入 main，合并提交为 `8a8d18ced6f96445df1a832997555fc7fe633e2c`。其累计预算账本、响应证据哈希、操作幂等键、防止失败后自动重放、历史成本导入和统一证据清单已进入 main。本轮又补齐 Reflection 与多 Agent 产品 Runtime、真实路线/天气建议接入、DSPy 配额保护和显式约束标签规则；专用隔离 PostgreSQL 后端回归为 **237 passed**（源码 SHA `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139`），全量 Ruff、mypy（54 个源码文件）和 Alembic schema check 通过。Chromium 产品 E2E 单独绑定早一版源码 `171208bb70b0943ab5b25ad2304579e013cfb6c9`；当前分支尚未创建新 PR，也没有精确 SHA GitHub CI 证据。

DeepSeek 仅经官方 API 访问；没有访问 Workbench/控制台、充值或更改账户设置。三次 DSPy/GEPA run 中，首次参数不兼容在请求前失败（零请求），探索性 b1 的标签包含未在用户文本中说出的结构化默认值且优化预算触顶，不能作效果结论；修正后的 b2 使用 `explicit-text-constraints-v1`，完成 10 次优化请求和两轮各 26 例的验证。基线与候选均为 **0.9201**，候选提示未改变，没有测得收益。DSPy 期间未打开 held-out，也未更新模型权重。随后当前分支零费用 E2E 在公开 `planning-research-v1` 上执行了 24 个 held-out 行的确定性/Fixture 产品回归；该公开 split 现已打开，但没有用于提示选择或调优，也不构成盲测或独立模型评估。

AWS 没有新调用；历史 USD 0.011583 未知费用仍未对账。三组 CPU-only 策略实验显示公开开发集比较器未优于确定性求解器。Agent Lightning 没有模型训练轨迹或权重更新。没有把 Docker 镜像推到未核实权限的仓库。

因此，工程局部验收可以通过，研究和产品总体仍为 `PARTIAL_GO`。这份报告不表示 v2.0.0 已完成或发布。

## 研究门结果

| 阶段 | 状态 | 结果和边界 |
| --- | --- | --- |
| A：真实模型工具调用 | 历史 DeepSeek Gate A v2 通过；AWS `NO_GO` | 历史结果保留。此次 DeepSeek 新增调用只用于 DSPy/GEPA；AWS 只读目录与 IAM 检查通过，但没有 Bedrock Runtime 推理调用。 |
| B：Direct LLM vs Hybrid | 有界合成试点完成 | 6 个任务、24 个最终实验臂中 20 个通过；小样本描述性证据。 |
| C：ReAct vs Plan-and-Execute | 部分受控证据 | 修正版比较中各 6/6 成功；早期协议偏差保留，不能推出一般优越性。 |
| D：Reflection | 部分 seeded-repair 试点 | 两个预设错误案例均一轮修复；未估计自然错误率或额外反思轮次收益。 |
| E：Memory & Multi-Agent | `PARTIAL_STOPPED` | V5 已使用唯一未曝光案例：Direct 与 Sequential 两臂通过；Supervisor 在两次调用后以 `RuntimeError` 停止，Parallel 按规则阻塞。六次调用估算 USD 0.001608 已包含在历史 218 次总数中；失败原始 dispatch 输出未保存。所有注册案例现已曝光，不重放。干净源码上的后续预检在发起模型目录或余额 API 请求前即因历史 batch 已存在而停止，新增 API/模型调用为零。 |
| F：DSPy / GEPA | 有界真实试点完成，无收益 | 修正标签后的 run 使用 DeepSeek `deepseek-flash`；10 次优化请求、52 次冻结验证请求。26 例基线与候选均为 0.9201，候选提示未变化。没有 held-out 或人工盲测。 |
| G：Agent Lightning / 策略学习 | 仅离线部分通过 | 既有本地 rollout/event 集成通过但没有模型训练轨迹。本轮 LinUCB 三组 seed 是纯 CPU 模拟研究，不是 Agent Lightning 训练。 |

## 本轮 CPU 策略实验

按已登记协议，在 `planning-research-v2` 的公开 TRAIN 与 DEVELOPMENT 数据上各跑三个 seed，共 78 次 TRAIN 执行；实际产生 20 个训练探索决策。每个 seed 的 DEVELOPMENT 数据未参与拟合。四个 development 比较器在各自 78 个评估行上都选择确定性 OR-Tools 策略，成功率与平均奖励均为 `1.0`，模拟 pseudo-regret 为 `0.0`。

结果支持的结论是：在当前可见模拟集上，各 router 未优于直接确定性执行。该 DEVELOPMENT 集曾公开，不是盲测；结果没有提升线上产品策略。

## 工程与安全验收

- 后端：最新研究分支 Ruff、Mypy 通过；专用隔离 PostgreSQL（`voyagemind_closure_test_20261208e`，源码 `99f1df02dbb0ef64bd0ed2c85a3bd629715a3139`）上 **237 passed**；Alembic 无 schema drift。预算迁移和历史账本重放不涉及原始产品数据库。
- 前端：当前分支 ESLint、Vitest **76 passed**、生产构建通过；Chromium E2E 全流程在隔离数据库通过，绑定源 SHA `171208bb70b0943ab5b25ad2304579e013cfb6c9`，创建 22 张本机截图。该本机 E2E 未重启 API 进程；进程重启持久性仍由 PR #10 CI 覆盖。
- 依赖审计：锁定 Python 依赖 `pip-audit` 与 npm 官方 registry audit 均报告无已知漏洞。
- 研究证据：统一清单覆盖 128 个资源、0 个本地 Markdown 断链、55 个 source commit 引用有效、22 个数据集哈希与来源资产匹配；保留并标记 2 项历史 checksum mismatch。
- GitHub 验收：PR [#10](https://github.com/miku-wwl/voyage-mind/pull/10) 已合并到 main；其头部 `6cc77496e728b0b5ef071fef149226c5a25acfa2` 的强制 CI 通过，包括 PostgreSQL 集成、浏览器重启持久性、历史 Gitleaks、前后端 Trivy `HIGH,CRITICAL` 门（运行 [47815589539](https://github.com/miku-wwl/voyage-mind/actions/runs/47815589539)）和 GitGuardian。当前研究分支新增代码尚待新 PR 和精确 SHA CI。
- 容器：本地构建与 CI 运行时验证通过；Trivy 对本次前后端镜像的 `HIGH,CRITICAL` 阻断门通过。没有本机 Gitleaks/Trivy/Grype/Syft；v0.5 的 8 项低危发现仍只是历史结果。未推送镜像，Docker Hub 权限未核实。
- 前端构建有 MapLibre 约 1.1 MB minified chunk 警告；不阻止构建，但后续可做代码拆分。
- 视觉 QA：桌面/手机截图未见阻断布局问题；小屏研究比较表仍需要横向滚动。
- PR #10 已合并；本轮研究分支尚未推送，仍待创建新 PR 和该精确 SHA 的 GitHub CI。当前代码未进入 main，也未发布 v2.0.0。

## 累计预算与授权边界

DeepSeek 历史估算为 **USD 0.212263**（218 次调用；476,555 输入 token；57,661 输出 token）。本轮新增 122 个模型请求，估算 USD 0.018001；累计 **USD 0.230264 / USD 1.00** 上限，估算余量 USD 0.769736；预留和未知费用均为零。模型目录和只读余额预检通过；没有输出余额数值、访问 Workbench/控制台、充值或更改账户设置。该金额是按 token 和保守峰时价格卡计算的估算，不是供应商交易账单。

AWS 历史保守新增估算 USD 0.051583，其中 USD 0.011583 仍属 unknown；相对 USD 4 运维 cap 余量 USD 3.948417，USD 1 预留未动。此次仅执行 6 次 AWS 只读控制面检查（STS、Bedrock 模型/推理档案目录、IAM 权限模拟），没有 Bedrock Runtime 推理调用。当前区域返回 82 个 ACTIVE system inference profiles，其中包含 `global.amazon.nova-2-lite-v1:0`；权限模拟显示 `bedrock:Converse` 可用。官方模型文档确认 Nova 2 Lite 支持 Converse 工具调用及 `any` 工具选择，但历史异常只保留了 `ValidationException` 类型，未保存具体校验消息；由于 USD 0.011583 未知账单仍未核清，不发起新的模型推理请求。AWS 最终账单仍 `PENDING`。本机没有发现适用的 Ollama/LM Studio/vLLM 等模型端点。未使用付费旅行服务、预订、付款、GPU/云训练、持久云资源或镜像发布。

## 发布决定与后续门槛

**不发布 v2.0.0。** 当前总体状态仍是 `PARTIAL_GO`。Gate E 仍缺完整 Supervisor/Parallel 多案例比较；唯一 V5 案例已部分执行且不可重放、Agent Lightning 原生模型优化/权重训练、独立人工盲评、实时旅行路线与天气的端到端行程验证、AWS 历史未知账单最终对账，以及镜像 Registry 发布权限。公开 held-out split 已被 Fixture/确定性 E2E 处理，不再称为 sealed 或 blind。PR #10 已合并；本轮新增研究分支尚待新 PR/CI。即使 DSPy 的有界合成试点已执行，也没有提示改进或泛化证据，不足以满足正式 v2.0.0 门槛。

逐项证据见 [`RESEARCH_INDEX.md`](RESEARCH_INDEX.md)、[`FINAL_ACCEPTANCE.json`](FINAL_ACCEPTANCE.json) 与 [`COST_RECONCILIATION.json`](COST_RECONCILIATION.json)。
