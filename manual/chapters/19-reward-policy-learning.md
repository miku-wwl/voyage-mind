# 第 19 章　Reward 与 Policy Learning

## 原理、动机与图

Policy Learning 学会根据上下文选择动作；不是把提示词改好，也不一定更新 LLM 参数。Reward 应由任务结果、独立约束检查和资源消耗组合而成，且要事先固定权重和失败硬门。探索不足会让 bandit 永远选择初始赢家；评估应冻结策略后再执行。

![LinUCB 以执行奖励更新动作估计](../diagrams/19-policy-learning.png)

## VoyageMind 的执行流程

`contextual_bandit.py` 的 LinUCB 使用部分可观测特征为六类 offline action 评分；Runner 在 180 个 TRAIN 回合更新参数统计量，冻结 checkpoint 后才对新 seed 任务评价。另一个登记实验用训练任务经验做 Top-5 检索、指导 router，并只根据该 arm 自己的新鲜结果追加经验。二者都在 CPU 合成环境运行。

源码：`backend/app/learning/contextual_bandit.py`、`backend/app/learning/reward.py`、`backend/scripts/run_cpu_policy_learning_v3.py`、`backend/scripts/run_cpu_experience_guided_v1.py`。

## 代码导读

检查特征不包含 split label 或答案，研究 Runner 也会拒绝外部 Provider。Reward 的硬约束违规会触发 hard gate；否则偏好分与工具使用成本才参与比较。区分 policy file 更新与模型权重更新：这次只有 bandit 统计状态更新。

## 零费用 Lab

读取 `CPU_POLICY_LEARNING_V3.json` 与 `EXPERIENCE_GUIDED_EXECUTION_V1.json` 中的 checkpoint SHA、arm summary 和 paired delta。重跑前应先提交干净源码并核验协议/结果哈希；该 Lab 不打开盲测集。

## 证据、失败与适用范围

V3 改用部分可观测的合成 route/weather tool-choice 环境：180 个训练回合实际更新 48 个策略参数后冻结 LinUCB，在 80 个新 seed 任务上获得 mean reward 0.749319、成功率 0.9625、硬约束违规率 0.0375；固定 deterministic 对照分别为 0.096875、0.5625 与 0.4375，固定 Hybrid 为 0.701261、0.925 与 0.075。LinUCB 的平均资源成本为 1.405 单位，高于 deterministic 的 0 和 Hybrid 的 0.86；该模拟没有模型调用、没有 LLM 权重训练，策略也未推广为线上默认。项目合成环境中的差异只支持描述性收益，不支持真实旅行或线上 LLM 的效果结论。

随后把 180 条被选中的训练经验用于另一个登记的 80 任务实验。Top-5 可观察风险桶命中率 1.0，但经验引导路由的 mean reward 0.699111，低于无经验路由和 retrieval-only 的 0.728536，也低于冻结 V3 LinUCB 对照 0.752580；引导改变了 76/80 个路由动作，却没有带来收益。经验记忆新增到 260 条；没有检索测试答案，也没有模型调用或权重更新。检索命中不等于决策价值。

**参考**：[LinUCB context bandits](https://arxiv.org/abs/1003.0146)、[Reward hacking survey](https://arxiv.org/abs/2209.13085)。
