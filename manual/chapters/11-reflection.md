# 第 11 章　Reflection：验证后修订

## 原理、动机与图

Reflection 在这里不是让模型自由复盘“思考过程”，而是将独立 Validator 的失败项作为下一轮受限输入，再生成一个候选并重新求解、验证。明确轮数可避免无限自我修正；历史候选应保留，才能比较改动和解释停止原因。

![Validator 反馈驱动的有界修订](../diagrams/11-reflection.png)

## VoyageMind 的执行流程

`reflection_rounds` 可以设为 0、1 或 2。当前运行时从首个验证失败开始，保留 `candidate_history` 和 `reflection_history`；达到轮数上限后结束。Fixture 模式覆盖相同控制流，但不证明模型能修复真实任务。本轮修正了 `0` 被当作默认 `1` 的语义缺陷。

源码：`backend/app/agent/runtime.py`、`backend/app/agent/state.py`、`backend/app/domain/schemas.py`、`backend/tests/test_agent_runtime.py`。

## 代码导读

从 `validate` 条件边追到 revision 节点，确认 feedback 是 Validator 的显式失败摘要，而不是隐藏 chain-of-thought。查看新增回归 `test_reflection_disabled_keeps_the_first_validator_failure_without_replanning`：0 轮时原验证失败被保留，验证只调用一次，没有 reflection/replan 事件。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_runtime.py -k reflection`。依次比较 0、1 轮设置，数一数验证次数、revision 次数和事件类型。不要调用 live model。

## 证据、失败与适用范围

历史 Gate D seeded-repair 只说明指定合成错误可按协议修订。本轮另登记了 8 个新任务，每个首轮 DeepSeek 候选都通过独立 Validator，因此自然错误为 0/8；Reflection 与 reflection-plus-solver 调用按协议跳过。该真实 API 观察不能估计修复成功率，因为样本里没有修复机会。它支持“在此批次不应为没有错误的结果额外调用反思”，不支持“Reflection 没有效果”。轮数为 0、1、2 的控制流合同测试仍需与 live 模型效果分开理解。

**参考**：[Self-Refine](https://arxiv.org/abs/2303.17651)、[GEPA 论文](https://arxiv.org/abs/2507.19457)。
