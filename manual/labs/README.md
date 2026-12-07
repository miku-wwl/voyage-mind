# 实验运行说明

这些课程实验默认离线、免费且不接触 Held-out Test。它们验证程序结构与可重复流程，不把 Fixture 结果包装成真实模型能力。

## 前置条件

Windows PowerShell：

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
uv sync --locked --extra dspy
```

仅 DSPy 章节需要 `--extra dspy`；其他章节可使用锁定的核心依赖 `uv sync --locked`。需要 PostgreSQL 的实验标明了 `POSTGRES`，只允许使用项目专用测试数据库。不要把生产库 URL 放入命令历史或提交到仓库。

## 快速零费用练习

```powershell
uv run pytest -q tests/test_agent_runtime.py tests/test_multi_agent.py tests/test_live_planning_observations.py
uv run pytest -q tests/test_memory_context.py
uv run pytest -q tests/test_research_architecture.py
uv run ruff check app tests scripts
```

按需要替换为章节给出的测试文件。测试名称可能随源码演进；先使用 `rg --files tests` 定位，再运行最小相关集合。所有测试均不调用真实模型；带 `LIVE`、`--execute` 或者 `--apply` 的研究命令不得当作普通实验执行。

## 数据与成本边界

- 运行 `scripts/prepare_dspy_optimization.py` 仅构造零调用数据计划；它不会生成优化后的提示词。
- `scripts/run_dspy_optimization.py --prepare` 需要已登记 Run/Batch 和精确 ready 文件，但不发送模型请求。只有研究协议已审查、DeepSeek API 官方余额与模型列表预检刚通过、预算账本可用时，才允许由明确的 `--execute` 入口发起受控实验。禁止访问 Workbench/控制台、打印密钥或充值。
- 不运行历史 `run_live_memory_multiagent_gate_e.py` 来重放已耗尽案例；也不打开 Held-out Test。
- 真实旅行提供方 smoke 有单独的 `--execute` 开关，正常产品测试保持 Fixture。
- AWS Bedrock 真实请求在历史未知费用未从最终账单核清前一律不运行。
