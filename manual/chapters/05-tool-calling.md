# 第 5 章　工具调用与证据来源

## 原理、动机与图

工具调用让模型提出有 schema 的动作，由运行时决定是否执行，并把结果作为 observation 返回。工具列表本身就是权限面；应限制参数、调用次数、网络范围、超时和副作用，并记录数据模式、来源、时间与新鲜度。

![注册工具、执行和观察](../diagrams/05-tool-evidence.png)

## VoyageMind 的执行流程

工具 registry 当前包含新西兰静态地点查询与模拟路线、住宿、机票。每个工具参数使用 Pydantic schema。启用只读观察时，单独的 provider 返回有界 OSRM 路线矩阵与 Open-Meteo 预报；系统把来源、抓取时间、许可证、TTL、可达状态与数据模式写入观察记录。通过 freshness 和 schema 检查的路线/天气矩阵可成为 OR-Tools 输入；缺失或过期观测仍标为未知，不会伪装为零时长或晴天。

源码：`backend/app/tools/providers.py`、`backend/app/tools/registry.py`、`backend/app/planning/live_observations.py`、`backend/app/api/services.py`。

## 代码导读

比较 `TOOL_DATA_MODES` 和 `LivePlanningObservation`：同一个字段必须能区分静态数据、模拟数据与在线数据。产品事件只存摘要，完整观察存最终结果中。`run_live_travel_provider_smoke.py` 要求显式 `--execute`，一轮最多 OSRM 与天气各一个请求。

## 零费用 Lab

运行 `uv run pytest -q tests/test_travel_providers.py tests/test_live_planning_observations.py`。验证 Fixture 仅返回合成路线；随后读保存的 `LIVE_TRAVEL_PROVIDER_SMOKE.json`，把其实时观察与 itinerary estimate 分栏比较。

## 证据、失败与适用范围

本轮新鲜路由矩阵实际进入 Solver：一个 120 分钟驾驶上限案例在模拟输入下为 81 分钟、可行；新 OSRM 输入为 231 分钟、不可行。另一次天气修订把 Open-Meteo 的 city-day 风险传入优化器并保存了新 revision。OSRM Demo Server 仅适合有界试用、要求 OSM/OSRM 署名且不保证服务；Open-Meteo 免费 API 限于非商业使用，数据依 CC BY 4.0 并需署名。预报和路线都是供应商观察/估计，不是正式封路、即时交通或实际驾驶保证。适用政策会变化，商用服务应采用有 SLA 与合适授权的数据源。

**参考**：[OSRM API 使用政策](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server)、[Open-Meteo 使用条款](https://open-meteo.com/en/terms)、[Open-Meteo 数据许可](https://open-meteo.com/en/license)、[LangChain tools](https://docs.langchain.com/oss/python/langchain/tools)。
