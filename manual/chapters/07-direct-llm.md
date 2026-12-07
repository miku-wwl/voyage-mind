# 第 7 章　Direct LLM 策略

## 原理、动机与图

Direct LLM 让模型直接返回完整旅行计划，路径短，便于做无工具/无求解器消融。代价是模型必须同时完成地点选择、预算分配、时间可行性和 schema 约束。它仍必须经过独立 Validator；“结构化 JSON”不能代替优化器或事实核验。

![Direct LLM 候选经验证后保存](../diagrams/07-direct-llm.png)

## VoyageMind 的执行流程

策略注册表中的 `LLM_DIRECT` 使用结构化 plan adapter 产出原始候选，不做自动修复。候选通过 itinerary schema 后进入独立约束检查；如不可行则记录失败。为了避免比较污染，Direct LLM 不调用 OR-Tools，Hybrid LLM + OR-Tools 作为另一研究臂单独运行。

源码：`backend/app/agent/strategies.py`、`backend/app/agent/plan_schemas.py`、`backend/app/agent/provider.py`、`backend/app/planning/optimizer.py`。

## 代码导读

在 `StrategySpec` 对比 `LLM_DIRECT` 和 `HYBRID_LLM_OR_TOOLS` 的 `uses_solver` 标记。跟进 `propose_live_plan` 的解析路径，以及服务层如何保存 validation checks。不能在 Direct 臂失败后偷偷调用 solver，否则会改变实验处理条件。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_runtime.py -k "direct or validation"`。给 Fixture 提供一个超出预算的候选，确认 Validator 标记失败而不是以 OR-Tools 改写结果。Lab 使用本地固定响应。

## 证据、失败与适用范围

DeepSeek Direct-vs-Hybrid Gate B 历史真实小样本结果保存在 `research/results/v1.1.0/PLANNING_STRATEGY_PILOT_DEEPSEEK_V1.json` 与后续修订文件中；结果受本项目求解基线和已暴露样本限制，不可外推为通用优劣。直接生成适合低约束、可容忍候选失败的建议；预算、驾驶或必须地点等硬要求多时应让确定性系统负责求解与校验。

**参考**：[Pydantic validation](https://docs.pydantic.dev/latest/concepts/validators/)、[JSON Schema](https://json-schema.org/learn/getting-started-step-by-step)。
