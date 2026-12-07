# 第 18 章　DSPy 与 GEPA 优化

## 原理、动机与图

DSPy 将模型程序写成签名与模块，再根据指标编译提示或示例；GEPA 使用执行反馈反思候选并搜索。优化对象是程序提示/演示，不等于更新基础模型权重。可复现优化需要冻结数据、指标、预算、模型版本、候选和 held-out 解封顺序。

![DSPy 从训练信号到冻结候选](../diagrams/18-dspy-gepa.png)

## VoyageMind 的执行流程

`build_dspy_constraint_program` 以 Trip constraint extraction 为任务；指标对 13 个字段逐项精确匹配。`build_dspy_examples` 只加载 TRAIN/DEVELOPMENT，Validation 必须先冻结候选，Held-out 永不进入优化。Runner 支持零请求 `--prepare` 和严格匹配 readiness artifact 的 `--execute` 两阶段。

源码：`backend/app/evaluation/dspy_optimization.py`、`backend/scripts/run_dspy_optimization.py`、`backend/tests/test_research_architecture.py`。

## 代码导读

关注 DSPy 3.5.0 的 GEPA 五参数 metric 合约、reflection LM 的独立预算保护、串行最多 60 次调用/256 output tokens，以及 USD 0.10 run/batch cap。DeepSeek 只走官方 API；执行前必须确认 model catalog 和 USD 0.20 只读余额 cushion。预检失败就在模型请求前终止。

## 零费用 Lab

在 `backend/` 运行 `uv run --locked --extra dspy pytest -q tests/test_research_architecture.py -k dspy`，然后运行 `uv run python scripts/prepare_dspy_optimization.py`。该准备命令不得传入 live execute 选项，输出为零模型调用的数据计划。

## 证据、失败与适用范围

旧 Gate F 仅生成过计划，未真实优化。本轮修正了 Adapter、GEPA metric/optimizer 合约和双阶段 runner；在清洁 commit 和预算登记完成前，仍不能宣称候选提示或性能变化。小数据提示优化适合低风险探索；它不能替代独立验证，也不能用验证集反复挑候选。

**参考**：[DSPy 论文](https://arxiv.org/abs/2310.03714)、[GEPA 论文](https://arxiv.org/abs/2507.19457)、[DSPy GEPA API](https://dspy.ai/api/optimizers/GEPA/)。
