# VoyageMind v1.0.0 → v2.0.0 研究收口报告

**日期：** 2026-12-07  
**最终研究状态：** `PARTIAL_GO`  
**v2.0.0 正式发布：** `NOT_RELEASED`

## 执行结论

已按授权顺序完成 DeepSeek API Gate A 至 Gate E 的有限研究运行，并完成 DSPy 零调用准备审查、Agent Lightning 本地 CPU 可行性检查和费用收口。证据支持“研究部分通过”，不支持宣称 VoyageMind v2.0.0 已完成或发布。

所有 DeepSeek 请求均经 API；按用户指示未访问 DeepSeek Workbench、未充值或更改账户设置。实验仅使用合成或项目自有旅行数据与模拟工具；没有调用付费旅行服务、预订、付款或创建持久化 AWS 资源。

## 研究门结果

| 阶段 | 状态 | 观察结果与边界 |
| --- | --- | --- |
| A：真实工具调用 | DeepSeek `GO`；AWS Bedrock `NO_GO` | DeepSeek Gate A v2 通过 5 项登记检查；之前的失败批次均保留。Bedrock 两次返回 `ValidationException`，未观察到模型响应或工具执行。 |
| B：Direct LLM vs Hybrid | 有界试点完成 | 6 个合成任务、24 个最终实验臂，20 通过、4 失败；每臂一次，结果为描述性证据。 |
| C：ReAct vs Plan-and-Execute | 部分受控证据 | 原试点的协议偏差保留；更正后 12 个实验臂，两策略各 6/6 任务成功。样本量和合成数据不足以支持一般优越性结论。 |
| D：Reflection | 部分、预置错误修复试点 | V3 完成两个预置错误案例；两例均在一轮反思后修复。未测自然错误率或第二轮反思增益。 |
| E：Memory & Multi-Agent | `PARTIAL_STOPPED` | V4 Memory 任务成功及冲突澄清检查均为 8/8，但 7/8 摘要超过 300 字符提示限制。Direct 与 Sequential 在两个合成案例完成；Supervisor 出现运行错误，Parallel 未完成。多智能体比较没有可支持的结论；已登记案例耗尽，未重试。 |
| F：DSPy / GEPA | `BLOCKED_PREREQUISITE_AND_PROVIDER` | 零调用准备审查；Gate E 未通过完整前置验收。现有 runner 只支持经单独授权的 OpenAI endpoint/model，未支持本次授权的 DeepSeek API。Held-out 集未打开，没有优化候选或 live validation。 |
| G：Agent Lightning / 策略学习 | `PARTIAL_GO`（仅离线） | 本地 CPU rollout/event 集成通过；没有生成合格的模型请求轨迹，因此原生优化及模型权重训练未执行。独立的 CPU LinUCB 试点 26 个 TRAIN、零探索，4 个路由器在 26/26 DEVELOPMENT 均成功，未观察到改进。 |

## 成本与资源

- **DeepSeek：**累计 218 次 API 模型调用；输入 476,555 tokens，输出 57,661 tokens；按登记高位 token 价格估算 **USD 0.212263**。已授权现有余额上限 USD 1.00，估算余量 USD 0.787737；reserved 和 unknown 均为 USD 0。该数字不是交易级账单，API 未提供逐笔扣费对账。余额 API 也不暴露自动充值设置，因此该账户设置状态未核实。未充值，也未访问 Workbench。
- **AWS：**4 次 Cost Explorer 查询按价格表估算 USD 0.04；Bedrock 两次失败尝试合计保留 USD 0.011583 为未知使用。保守增量估算 **USD 0.051583**，最终账单状态 `PENDING`。相对 USD 4.00 运维上限余量 USD 3.948417；USD 1.00 安全预留未动用。AWS 查询延迟估算为零不能结清这两次未知尝试。
- **资源与旅行服务：**没有创建持久化 AWS 资源；没有付费旅行 API、预订或支付；没有 GPU、云训练或权重更新。

完整数值和限制见 [成本对账](COST_RECONCILIATION.json)。

## 工程与发布验收

研究收口通过普通 PR 合并至 `main`：

- PR：[VoyageMind PR #9](https://github.com/miku-wwl/voyage-mind/pull/9)
- main 合并提交：`165178fefa16e2f748926755ae39dc338dc28f6a`
- 精确 main 工作流：[CI run 47772125526](https://github.com/miku-wwl/voyage-mind/actions/runs/47772125526) — 全部通过。包括 secret scan、Ruff、Mypy、依赖审计、前端检查与浏览器测试、PostgreSQL/backend 集成测试、真实 Chromium 产品流程、重启后的数据库持久性验证、容器构建/运行/镜像扫描。
- PR head CI 也通过；本地专项研究测试为 49 passed，Ruff 及 51 个 backend 文件的 Mypy 检查通过。CI 有 Node.js 20 弃用提示（runner 当前强制 Node.js 24），该提示未导致作业失败。

研究索引、原始记录及限制已提交并保留在 [main 研究索引](https://github.com/miku-wwl/voyage-mind/blob/165178fefa16e2f748926755ae39dc338dc28f6a/docs/research/RESEARCH_INDEX.md) 和 [v1.1.0 结果目录](https://github.com/miku-wwl/voyage-mind/tree/165178fefa16e2f748926755ae39dc338dc28f6a/research/results/v1.1.0)。原有失败、修正批次和停止状态均保留；旧的 interim 输出文件没有覆盖。

**发布决定：不发布 v2.0.0。** Gate E 尚未完整验收，DSPy live 优化与 Agent Lightning 训练均未执行，真实旅行服务集成未测试。该成果仅作为明确标记的部分研究收口。


