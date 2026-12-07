# 第 8 章　ReAct：行动与观察

## 原理、动机与图

ReAct 把下一步行动与外部观察交替起来：模型先根据当前任务选择工具，收到结果后再决定是否需要另一动作。它适合事实缺失或问题会随观察改变的任务；它也增加延迟、费用与工具误用机会，所以必须有轮数上限、权限边界和停止条件。

![ReAct 的受限行动观察循环](../diagrams/08-react-loop.png)

## VoyageMind 的执行流程

LangGraph 的工具循环保存消息、步骤数与 observation。Fixture agent 根据已观测数据选择注册工具；LIVE_MODEL adapter 可绑定具体工具，但不能把隐藏推理链记录为 UI 事件。停止由任务完成、无合法工具、模型结束或最大步骤控制。

源码：`backend/app/agent/runtime.py`、`backend/app/agent/state.py`、`backend/app/agent/provider.py`、`backend/app/tools/registry.py`。

## 代码导读

从 `select_tools` 到 `execute_tools` 再返回条件边。观察记录包含 arguments、状态、duration、data mode 和来源。浏览 `fixture_agent_message`，理解确定性演示如何模仿 action-observation 形状，但不假装是 LLM reasoning。

## 零费用 Lab

运行 `uv run pytest -q tests/test_agent_runtime.py -k "tool or react"`。核对每次工具调用都有合法 schema 和结果事件；再用取消测试确认图在节点边界退出。不要将模拟路线解读为真实导航。

## 证据、失败与适用范围

Gate C 已有真实 DeepSeek ReAct 与 Plan-and-Execute 小型比较，原始 JSON/CSV 及 preregistration 位于 `research/results/v1.1.0/REACT_VS_PLAN_EXECUTE_DEEPSEEK_*`。这不是盲评，且预算、工具和样本集受到项目限制。ReAct 适合可以逐步查证的开放任务；长链路或高风险写操作要引入人工确认和更强的幂等/权限隔离。

**参考**：[ReAct 论文](https://arxiv.org/abs/2210.03629)、[LangGraph tools](https://docs.langchain.com/oss/python/langgraph/overview)。
