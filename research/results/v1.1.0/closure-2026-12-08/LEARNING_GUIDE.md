# VoyageMind 工程与研究复现指南

本指南带你复现本次本地验收，并说明如何阅读研究边界。命令从仓库根目录执行；需要 Windows PowerShell、Python/uv、Node/pnpm 与 Docker。CPU 策略实验为零模型调用；不要在没有重新核对预算授权的情况下运行 live runner。

## 1. 复现本地门禁

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
uv run --locked ruff check app scripts tests
uv run --locked mypy app scripts/run_dspy_optimization.py
```

后端 PostgreSQL 集成测试需要专用测试数据库。此次结果使用 `voyage-mind-closure-test-pg-20261207` 容器内的隔离数据库 `voyagemind_final_research`；不要把产品数据库当作测试目标。

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
# Point this only at a dedicated, disposable test database already migrated to head.
$env:VOYAGEMIND_DATABASE_URL = "postgresql+psycopg://<test-user>:<test-password>@127.0.0.1:<test-port>/<test-database>"
$env:VOYAGEMIND_TEST_DATABASE_URL = $env:VOYAGEMIND_DATABASE_URL
$env:VOYAGEMIND_DATA_MODE = "SIMULATED_DATA"
$env:VOYAGEMIND_LIVE_DATA_ENABLED = "false"
Remove-Item Env:VOYAGEMIND_MODEL_MODE -ErrorAction SilentlyContinue
Remove-Item Env:VOYAGEMIND_MODEL_PROVIDER -ErrorAction SilentlyContinue
uv run --locked --extra dspy pytest -q
Set-Location D:\workshop\dec\voyage-mind\frontend
pnpm lint
pnpm test
pnpm build
```

## 2. 复现 CPU 策略学习

注册协议在 `../closure-2026-12-07/CPU_POLICY_LEARNING_V2_PROTOCOL.json`。执行器要求源代码已提交且工作树干净；它使用固定的公开数据集、三个 seed 和 CPU。

```powershell
Set-Location D:\workshop\dec\voyage-mind\backend
uv run --frozen python -m scripts.run_cpu_policy_learning_replicates --output ..\research\results\v1.1.0\closure-2026-12-08\CPU_POLICY_LEARNING_V2.json
```

注意：输出路径是相对 `backend` 的 `..\research`，用于指向仓库内 `research`。执行前后都应核对输出路径、源 SHA、数据集 SHA 和协议。结果不是对盲测集的泛化证明，也不是产品策略升级依据。

## 3. 阅读费用与实验状态

- `COST_RECONCILIATION.json`：累计估算、剩余授权上限、AWS unknown 与本轮新费用。
- `DSPY_OPTIMIZATION_RESULTS.json`：保留一次零调用 Adapter 失败、一次无效目标标签的探索性 run，以及修正后的真实 DSPy/GEPA no-gain 结果。
- `DSPY_VALIDATION_RESULTS.csv`：并排比较两轮 baseline/candidate 结果；只有 `explicit-text-constraints-v1` 的 b2 可作为有效的合成集验证试点。
- `INDEPENDENT_EVALUATION_RESULTS.json`：区分 E2E 已处理的公开 held-out split 与未执行的独立人工盲评。
- `AGENT_LIGHTNING_RESULTS.json` 与 `POLICY_LEARNING_RESULTS.json`：区分 rollout 集成、策略学习与模型权重训练。

## 4. 阅读门禁与证据

先读 `FINAL_RESEARCH_REPORT.md`，再看 `FINAL_ACCEPTANCE.json`。`browser-evidence/` 中的历史 fixture/simulated-data Chromium 截图属于 PR #10 验收；`BROWSER_E2E_CURRENT.json` 记录当前分支 E2E。该 E2E 在 DSPy 试点冻结后处理了公开 `planning-research-v1` 的 24 个 held-out 行，但仅用于零费用 Fixture/确定性产品回归，不能称为盲测或独立模型评估。未完成的实验会标成 `NOT_EXECUTED` 或 `PARTIAL_GO`；不要把缺失的结果推断成通过。

## 学习目标

完成复现后，你应能够：

1. 解释为什么项目级预算要和 run/batch 预算并列。
2. 追踪 reserve → settle/unknown → append-only usage event 的状态变化。
3. 说明为什么一次已持久化请求失败后不能自动重放。
4. 区分确定性策略、离线 bandit、Agent Lightning rollout 和 LLM 权重训练。
5. 根据 `PARTIAL_GO` 证据列出发布前还缺少的独立验证。

## 自测题

- 若调用超时且无法确认服务端是否计费，账本应记为什么状态？它如何影响可用预算？
- 为什么三个 seed 的公开 development 成功率 100% 仍不能证明泛化？
- 一份干净的依赖审计能否替代容器镜像扫描和历史 secret scan？请分别说明覆盖范围。
- 哪些具体门槛完成后，才可以重新评估 v2.0.0 发布？
