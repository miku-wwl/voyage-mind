# 第 19 章　Reward 与 Policy Learning

## 原理、动机与图

Policy Learning 学会根据上下文选择动作；不是把提示词改好，也不一定更新 LLM 参数。Reward 应由任务结果、独立约束检查和资源消耗组合而成，且要事先固定权重和失败硬门。探索不足会让 bandit 永远选择初始赢家；评估应冻结策略后再执行。

![LinUCB 以执行奖励更新动作估计](../diagrams/19-policy-learning.png)

## VoyageMind 的执行流程

`contextual_bandit.py` 的 LinUCB 使用特征向量和 ridge-regularized 线性估计为可用 offline action 打分；`reward.py` 从新鲜运行结果和独立检查计算 reward。Runner 先在 TRAIN 更新，随后冻结策略于公开 DEVELOPMENT 执行，且不会读取 Held-out。

源码：`backend/app/learning/contextual_bandit.py`、`backend/app/learning/reward.py`、`backend/scripts/run_cpu_policy_learning_replicates.py`、`backend/app/learning/policy.py`。

## 代码导读

检查特征不包含 split label 或答案，研究 Runner 也会拒绝外部 Provider。Reward 的硬约束违规会触发 hard gate；否则偏好分与工具使用成本才参与比较。区分 policy file 更新与模型权重更新：这次只有 bandit 统计状态更新。

## 零费用 Lab

读取 `research/results/v1.1.0/closure-2026-12-08/CPU_POLICY_LEARNING_V2.json` 的 seed、action count 与 pseudo-regret。若要重跑完整 CPU replicates，按 protocol 先提交 clean source，再使用 `uv run python scripts/run_cpu_policy_learning_replicates.py --help` 查看参数；不打开 held-out。

## 证据、失败与适用范围

三 seed 共 fresh TRAIN 78 次。三种公开 Development 比较器每组 78 行都选择 deterministic OR-Tools，成功率和平均 reward 为 1.0，平均 simulator pseudo-regret 为 0；没有观测到相对收益。动作只有两个离线路径，任务公开，且环境确定性高。这说明本设置下策略退化到固定解，不证明真实模型 routing。Policy Learning 适合动作可枚举且有可靠反馈的路由；不适合把一个小合成分数宣传为生产学习。

**参考**：[LinUCB context bandits](https://arxiv.org/abs/1003.0146)、[Reward hacking survey](https://arxiv.org/abs/2209.13085)。
