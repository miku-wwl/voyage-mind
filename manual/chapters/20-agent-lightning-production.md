# 第 20 章　Agent Lightning 与生产 Agent Engineering

## 原理、动机与图

Agent Lightning 将既有 Agent 的可观察 rollout 转成训练框架可消费的轨迹；它是训练基础设施，不是“接入 SDK 即训练”。必须有可学习的模型调用轨迹、reward/optimizer、兼容 runtime、可负担算力及安全实验审批。没有权重变化就应报告没有训练。

![生产 Agent 的运行、轨迹和学习分层](../diagrams/20-lightning-production.png)

## VoyageMind 的执行流程

本轮新增一次 Agent Lightning 1.0.3 本机 local-controller live rollout。Agent 接收一个 Queenstown 区域任务，经 VoyageMind 计费 Provider helper 发出 1 次 DeepSeek 请求，再完成 3 个工具调用；独立 OR-Tools/Validator 检查硬约束，生成并持久化 1 个 reward event。controller 正常关闭，trip/revision、脱敏事件和 Usage Ledger 均已持久化。`is_train=false`、`training_eligible=false`；这不是 AGL model proxy 训练轨迹，路线、住宿与活动价格仍来自静态/合成数据。

源码：`backend/app/learning/agent_lightning.py`、`backend/scripts/run_agent_lightning_live_probe.py`、`backend/scripts/run_agent_lightning_live_model_action.py`、`backend/app/api/services.py`。

## 代码导读

阅读本机 controller worker 与结果 JSON 的 `events`、`provider_usage_event_count`、`independent_reward_verified` 和 `training_eligible`。Agent Lightning store 是进程内 controller 的轨迹层；VoyageMind PostgreSQL 的 Run、用量账本、事件与 checkpoint 承担应用持久化。把一条 rollout 转成可观察事件是集成，不会自动训练参数。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_lightning_live_trace.py`，再阅读 `AGENT_LIGHTNING_LIVE_ROLLOUT_V1_RESULTS.json` 中的事件类别、成本与训练标记。Lab 只检查已保存的证据，不会再次调用 API，也不启动 GPU/cloud training。

## 证据、失败与适用范围

单次 live rollout 的 token 估算为 USD 0.000852（1,845 输入、248 输出），不是交易账单。协议没有执行 optimizer step；没有权重、checkpoint 或语言模型能力发生训练性变化。固定版本 Agent Lightning 1.0.3 在本机暴露的 trainable path 依赖 VERL/GPU，当前无授权 GPU/云训练环境，故 native optimization 被准确记为未执行。CPU LinUCB 是另一类策略统计更新，不能改称 Agent Lightning optimizer。适用于已有训练轨迹与可训练模型的条件未满足时，应只报告 rollout 集成。**参考**：[Agent Lightning 论文](https://arxiv.org/abs/2508.03680)、[Agent Lightning 官方仓库](https://github.com/microsoft/agent-lightning)、[LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)。

截至 2026-12-08 检查的官方训练指南也要求安装 VERL 与 vLLM 的 GPU 栈；官方单机 quick start 以 1×A100 为基线，且注明本地 runner 不支持原生 Windows。当前仓库与授权环境没有相应 GPU/WSL 训练栈、训练模型、优化器步骤或新训练轨迹，因此不启动新的训练环境。具体要求以 [官方安装](https://github.com/microsoft/agent-lightning/blob/main/docs/00-installation.md) 与 [quick start](https://github.com/microsoft/agent-lightning/blob/main/docs/01-quick-start.md) 为准；该依据只说明所检查的官方路径，不声称其他硬件或算法不存在。

## 研究候选的发布流程

VoyageMind v2.0.0 稳定产品范围已经批准。发布流程要求安全检查通过、PR #13 正常合并、精确 main CI 验收，并对镜像、PDF、研究归档和公开下载进行独立核验。产品 Release 不表示原始完整研究全部完成：Agent Lightning 原生优化、GPU 级 LLM 权重训练与独立盲评属于后续研究，AWS 历史账单单独对账；原始完整研究范围仍为 PARTIAL_GO。请在 GitHub Release 的 `FINAL_PUBLICATION_RECORD.json` 中核对实际源 SHA、CI、镜像 Digest 和附件哈希。
