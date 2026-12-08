# 第 10 章　LLM + OR-Tools 混合规划

## 原理、动机与图

语言模型擅长从模糊文本提出候选，但数值约束需要明确建模。Hybrid 将职责拆开：LLM 负责候选与证据，CP-SAT 在整数变量和显式约束上搜索，独立 Validator 再检查保存结果。求解器只对已编码的约束负责，不会自动理解所有旅行常识。

![候选、整数优化和独立检查](../diagrams/10-hybrid-solver.png)

## VoyageMind 的执行流程

LangGraph 收集地点与偏好候选。启用只读观察时，Provider 先返回有限路线矩阵和逐日天气；`solver_inputs_from_observations` 排除过期、缺失或格式不合法的数据。`optimize_itinerary` 将预算缩放为整数，构造地点、过夜和路线变量，再把路线时长、可达状态与 city-day 天气风险送入 CP-SAT。独立 Validator 检查已保存的结果；所选 OSRM geometry 只有在路线资格条件满足时才会额外查询。

源码：`backend/app/planning/live_observations.py`、`backend/app/planning/optimizer.py`、`backend/app/planning/assessment.py`、`backend/app/api/services.py`。

## 代码导读

阅读 `solver_inputs_from_observations` 如何把来源、抓取时间、可达性、距离与时长转换为矩阵，再追踪 `_route_with_live_matrix` 怎样把该矩阵交给优化器。CP-SAT 仍是确定性求解器；实时 Provider 只替换输入事实，并不替代独立验证。单个 120 分钟驾驶上限案例中，模拟路线估算 81 分钟可行，新的 OSRM 路线为 231 分钟而不可行。V1.2 另有一条所选路线的对应 OSRM LineString 被保存；这证明矩阵值进入模型和几何与选路匹配，但不代表实时交通或实际驾驶时间保证。

V1.3 单例修订用 Open-Meteo city-day 降雨风险改变了 OR-Tools 的候选：无天气的离线反事实选择 Rotorua → Taupō，带已保存预报的反事实与持久化 revision 2 选择 Rotorua → Auckland。原 revision 1 保留。该策略只按城市与日期筛选高降雨风险，不判断某一项活动是否应改为室内；这是一例研究级证据，不是通用天气决策器。

## 零费用 Lab

运行 `uv run pytest -q tests/test_optimizer.py tests/test_agent_runtime.py`。修改本地请求中的预算或最大驾驶时长，确认解的可行性改变；测试后还原。不要对比本章的模拟货币值与外部报价。

## 证据、失败与适用范围

CP-SAT、矩阵注入和天气重规划合同测试通过，V1.2/V1.3 各有一次有限 live read-only 行程证据。OSRM demo 路由不是导航或实时交通；Open-Meteo 预报不是官方警报。住宿与活动仍是模拟估价，未验证库存或营业时间。混合方法适合输入来源和硬约束可描述的任务；缺少可靠数据时，系统应保留未知，而不是声称真实可行。

**参考**：[OR-Tools CP-SAT](https://developers.google.com/optimization/cp/cp_solver)、[约束规划介绍](https://developers.google.com/optimization/cp)。
