# 第 18 章　DSPy 与 GEPA 优化

## 原理、动机与图

DSPy 将模型程序写成签名与模块，再根据指标编译提示或示例；GEPA 使用执行反馈反思候选并搜索。优化对象是程序提示/演示，不等于更新基础模型权重。可复现优化需要冻结数据、指标、预算、模型版本、候选和 held-out 解封顺序。

![DSPy 从训练信号到冻结候选](../diagrams/18-dspy-gepa.png)

## VoyageMind 的执行流程

`build_dspy_constraint_program` 以显式约束抽取为任务；指标对 13 个候选字段逐项精确匹配，但目标值只由目标文本中明确出现的约束生成（`explicit-text-constraints-v1`）。这可避免把结构化 TripRequest 中用户没有说出的默认值泄漏到标签。`build_dspy_examples` 只加载 TRAIN/DEVELOPMENT，Validation 必须先冻结候选，Held-out 永不进入优化。Runner 支持零请求 `--prepare` 和严格匹配 readiness artifact 的 `--execute` 两阶段。

源码：`backend/app/evaluation/dspy_optimization.py`、`backend/scripts/run_dspy_optimization.py`、`backend/tests/test_research_architecture.py`。

## 代码导读

关注 DSPy 3.5.0 的 GEPA 五参数 metric 合约、reflection LM 的独立预算保护、20 次优化模型请求（GEPA 指标调用上限为 8）和两轮完整 26 例验证，共最多 72 次请求/256 output tokens；run 与 batch 各封顶 USD 0.10。DeepSeek 只走官方 API；执行前必须确认 model catalog 和 USD 0.20 只读余额 cushion。预检失败就在模型请求前终止。DSPy 的 canonical OpenAI Chat adapter 在构造请求时识别 `reasoning_effort`；DeepSeek 关闭推理应传 `reasoning_effort="none"`，不能把 DeepSeek 专用的 `thinking={"type":"disabled"}` 当成通用 OpenAI 参数。离线合同测试通过 `build_request` 检查最终请求，不触达网络，也不预留预算。

## 零费用 Lab

在 `backend/` 运行 `uv run --locked --extra dspy pytest -q tests/test_research_architecture.py -k dspy`，然后运行 `uv run python scripts/prepare_dspy_optimization.py`。该准备命令不得传入 live execute 选项，输出为零模型调用的数据计划。

## 证据、失败与适用范围

首次模型参数不兼容的 run 在请求前失败，账本无调用或费用。参数修正后的 b1 发生 60 次请求，但标签误把结构化请求中未出现在用户文本里的默认值当作真值，且 GEPA 触及优化预算上限；其 0.358/0.358 仅是无效流程探索，不能代表抽取质量。随后 b2 使用 `explicit-text-constraints-v1`，完整完成 10 次优化模型请求和两轮 26 例验证，共 62 次请求，没有触及预算上限。基线与候选验证准确率均为 **0.9201**，差值为 **0**；GEPA 选中的提示没有变化。因此本次有界真实 API 优化试点已执行完成，结论是没有测得收益，而不是“优化成功”。

这仍只是合成数据上的提示搜索：没有打开 Held-out Test，没有进行独立人工盲评，也没有更新任何模型权重。该次调用共使用 14,714 个输入 token、3,750 个输出 token，价格卡估算 USD 0.008940；这是本地估计，不是供应商账单。可复现实验结果见 `research/results/v1.1.0/closure-2026-12-08/DSPY_OPTIMIZATION_RESULTS.json` 与 `DSPY_VALIDATION_RESULTS.csv`。

**参考**：[DSPy 论文](https://arxiv.org/abs/2310.03714)、[GEPA 论文](https://arxiv.org/abs/2507.19457)、[DSPy GEPA API](https://dspy.ai/api/optimizers/GEPA/)。
