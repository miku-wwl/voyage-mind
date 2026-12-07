# 第 20 章　Agent Lightning 与生产 Agent Engineering

## 原理、动机与图

Agent Lightning 将既有 Agent 的可观察 rollout 转成训练框架可消费的轨迹；它是训练基础设施，不是“接入 SDK 即训练”。必须有可学习的模型调用轨迹、reward/optimizer、兼容 runtime、可负担算力及安全实验审批。没有权重变化就应报告没有训练。

![生产 Agent 的运行、轨迹和学习分层](../diagrams/20-lightning-production.png)

## VoyageMind 的执行流程

项目曾在隔离 WSL Python 3.12 CPU 环境运行 Agent Lightning 1.0.3 LocalReconciler，调用真实 VoyageMind OR-Tools worker，收集 task/tool/observation/reward 事件，并得到 reward 0.8889。该 rollout 标记 `is_train=false`，没有 model request；后续清理重试只验证 shutdown，不是新增样本。

源码：`backend/app/learning/agent_lightning.py`、`backend/scripts/run_agent_lightning_native_probe.py`、`backend/app/api/services.py`、Docker/CI 配置。

## 代码导读

阅读 `VoyageMindNativeProbeAgent.run`：它调用求解器和独立校验，再以事件形式报告 reward。继续读结果 JSON 的 `native_optimization`、`model_weight_training` 与 model call 字段。数据库中的 Run、预算 ledger、事件和 checkpoint 分别承担业务、费用、观察和恢复职责。

## 零费用 Lab

运行 `uv run pytest -q tests/test_research_architecture.py -k "agent_lightning or policy"`，再审查 `AGENT_LIGHTNING_RESULTS.json` 和原生 rollout 结果的 `is_train`/model request。不要重新启动 WSL AGL 或 GPU/cloud training。

## 证据、失败与适用范围

Agent Lightning 原生 CPU rollout/event integration 有限通过；原生 optimizer 未执行，模型权重训练未执行。官方训练路径依赖 Linux GPU 栈；本机没有 NVIDIA GPU，且云训练不在授权内。生产工程本身有 API、PostgreSQL、预算治理、Compose 和 CI，但仍是单用户研究产品。AGL 适用于已有稳定 rollout 与可训练模型的研究；不应把记录了一条工具事件等同于强化学习。

**参考**：[Agent Lightning 论文](https://arxiv.org/abs/2508.03680)、[Agent Lightning 官方仓库](https://github.com/microsoft/agent-lightning)、[LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)。
