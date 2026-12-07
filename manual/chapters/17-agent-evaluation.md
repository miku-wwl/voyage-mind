# 第 17 章　Agent 评估与数据隔离

## 原理、动机与图

评估先把“正确”定义成可观测指标，再隔离开发、选择和最终评估数据。Agent 任务常同时包含成功率、硬约束、工具效率、时延、费用与结果质量；单一平均分会隐藏灾难性违规。独立 validator 与模型自评应分开。

![数据拆分、执行轨迹与独立评分](../diagrams/17-evaluation.png)

## VoyageMind 的执行流程

`planning-research-v2` 用 scenario ID、split、license、expected outcomes 和 leakage group 描述案例。评估 Runner fresh-exec 各策略，记录 trajectory、tool observations、约束违例和 cost estimates；独立脚本再核对结果。DSPy 准备逻辑禁止 Held-out 进入候选训练，Validation 只在 candidate frozen 后读取。

源码：`backend/app/evaluation/datasets.py`、`backend/scripts/evaluate_planning_research.py`、`backend/app/evaluation/trajectory.py`、`backend/scripts/run_dspy_optimization.py`。

## 代码导读

检查 `_selected_scenarios`、`candidate_constraint_check`、dataset SHA 和 split 过滤。时间预算与模型预算应作为实验条件记录。已公开或反复调试过的 Development split 不能叫 blind；人工盲测需要评审者不知道 arm 标签，且保留真实评分记录。

## 零费用 Lab

运行 `uv run python scripts/evaluate_planning_research.py --help` 查看可用 Dataset/Split，再运行单个 DEVELOPMENT fixture 评估（默认离线）。核对结果里的 source SHA、dataset SHA、策略 ID 和模型调用数。不要指定 HELD_OUT_TEST。

## 证据、失败与适用范围

项目已具备 evaluator 与 independent deterministic checks，但本轮没有独立人工盲测。当前分支的 Fixture/确定性产品 E2E 在 DSPy b2 冻结后处理了公开 `planning-research-v1` 的 24 个 `held_out_test` 行；该公开 split 已不再视为封存证据，也不能当成盲测或 live-model 结果。历史公开开发集上的 CPU router 数据只有描述性意义。评估基础设施适合重复执行已冻结协议；小样本不能证明总体优越，模型自身打分也不能替代外部人工或客观规则。

**参考**：[AgentBench](https://arxiv.org/abs/2308.03688)、[WebArena](https://arxiv.org/abs/2307.13854)、[HELM](https://arxiv.org/abs/2211.09110)。
