# 第 5 章　工具调用与证据来源

## 原理、动机与图

工具调用让模型提出有 schema 的动作，由运行时决定是否执行，并把结果作为 observation 返回。工具列表本身就是权限面；应限制参数、调用次数、网络范围、超时和副作用，并记录数据模式、来源、时间与新鲜度。

![注册工具、执行和观察](../diagrams/05-tool-evidence.png)

## VoyageMind 的执行流程

工具 registry 当前包含新西兰静态地点查询与模拟路线、住宿、机票。每个工具参数使用 Pydantic schema。另一个只读观察服务可独立查询 OSRM 路线与 Open-Meteo 天气，并写入 `external_observations`；结果有提供方、时间、许可证、TTL 和 `ADVISORY_ONLY` 标签，不影响 fixture 求解器输入。

源码：`backend/app/tools/providers.py`、`backend/app/tools/registry.py`、`backend/app/planning/live_observations.py`、`backend/app/api/services.py`。

## 代码导读

比较 `TOOL_DATA_MODES` 和 `LivePlanningObservation`：同一个字段必须能区分静态数据、模拟数据与在线数据。产品事件只存摘要，完整观察存最终结果中。`run_live_travel_provider_smoke.py` 要求显式 `--execute`，一轮最多 OSRM 与天气各一个请求。

## 零费用 Lab

运行 `uv run pytest -q tests/test_travel_providers.py tests/test_live_planning_observations.py`。验证 Fixture 仅返回合成路线；随后读保存的 `LIVE_TRAVEL_PROVIDER_SMOKE.json`，把其实时观察与 itinerary estimate 分栏比较。

## 证据、失败与适用范围

此前一次真实只读 smoke 获取 Auckland–Rotorua 路线 226.712 km、约 10,370 秒，并覆盖 2026-12-10/11 两天预报；这是单次调用证明，不是路线可靠性基准。公共演示服务会限流且无 SLA；天气预报会变化。工具适合补充可追溯观察，不适合预订、付款或证明实际出行可行性。

**参考**：[OSRM API](https://project-osrm.org/docs/v5.24.0/api/)、[Open-Meteo API](https://open-meteo.com/en/docs)、[LangChain tools](https://docs.langchain.com/oss/python/langchain/tools)。
