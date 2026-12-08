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

冻结候选后，新 seed 前瞻挑战 V1.1 对 24 个静态/合成案例运行确定性求解器：12 个可行与 12 个不可行任务全部正确，24/24 通过独立约束和构造证明检查，模型调用为 0。这是求解器在受控输入上的 generated evaluation，不是 LLM 泛化评估。首个生成版本在 14 次本地求解后遇到超出 schema 的输入；预测未持久化、没有计分，失败被单独保留且未重放。V1.1 使用新 seed 和先验输入校验修正了流程。

随后在候选源冻结后登记了 6 个新任务，使用同一个 DeepSeek API 提案分别评分 Direct，并把同一份地点候选和已保存的固定路线矩阵交给 OR-Tools 做配对 Hybrid 评分。六项均仅发起一次模型请求；Direct 与 Hybrid 都是 6/6 任务成功、0 项独立硬约束违规，并正确识别了全部 3 个不可行任务。token 用量估算成本为 USD 0.003766，账本链校验有效，未知与预留费用为零。三项任务不可行不表示模型训练完成，也不代表广泛泛化。

共享模型提案在六项中都保留了路线几何、实时价格和实时库存这三类未知信息。当前 Hybrid 求解器评估器对无行程的不可行结果没有独立的 typed unknown-preservation 评分字段，因此报告共享提案中的未知项，而不把该 arm 的零计数解释为它已丢弃未知信息。该试点使用单一可变模型别名、小样本与历史路线快照；此前公开的 held-out 数据也不能再称为封存或盲测。结果和费用记录见 `research/results/final-freeze-2026-12-08/LIVE_PROSPECTIVE_PROTOCOL_V1.json` 与 `LIVE_PROSPECTIVE_RESULTS_V1_FINAL.json`。两个运行器状态/费用格式误判均在无重试前提下保留了原始部分结果和修订记录。

匿名评审包和评分表已经生成，但独立评审者尚未完成评分。当前分支 Fixture/确定性 E2E 还处理过公开 held-out 行，因此这些行不再是盲测证据。独立人工盲评、隐藏新任务集以及 live LLM 泛化仍未执行；不要把“24/24”外推到这些边界之外。

**参考**：[AgentBench](https://arxiv.org/abs/2308.03688)、[WebArena](https://arxiv.org/abs/2307.13854)、[HELM](https://arxiv.org/abs/2211.09110)。
