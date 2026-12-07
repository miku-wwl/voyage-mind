# VoyageMind — AI Agent Engineering

## Planning, Evaluation, Optimization and Learning

本教材以 VoyageMind 仓库为案例，面向能够运行 Python 项目的学习者。它解释代理如何从请求走到可检查的旅行计划，也说明系统如何处理工具、约束、持久化、评估、优化与学习。内容基于仓库当前源码和截至 2026-12-08 已保存的研究记录；“已实现”与“已通过研究验证”是两种不同状态。

> **研究诚信标记**：`离线已验证` 表示本机 Fixture/CPU/数据库测试；`真实 API 已验证` 只用于有保存请求结果的真实 API 记录；`未执行` 不得解释为成功；`阻塞` 表示仍有授权、余额、账单或设备前提。所有旅行费用和行程值都是估计，除非明确标记来自实时只读服务。产品默认使用 Fixture，不自动预订或付款。

## 章节

1. [LLM Agent 基础](chapters/01-agent-fundamentals.md)
2. [LangGraph 架构与持久化](chapters/02-langgraph-architecture.md)
3. [模型 Provider 工程](chapters/03-provider-engineering.md)
4. [结构化输出与类型边界](chapters/04-structured-output.md)
5. [工具调用与证据来源](chapters/05-tool-calling.md)
6. [可靠性、预算与恢复](chapters/06-reliability.md)
7. [Direct LLM 策略](chapters/07-direct-llm.md)
8. [ReAct：行动与观察](chapters/08-react.md)
9. [Plan-and-Execute](chapters/09-plan-and-execute.md)
10. [LLM + OR-Tools 混合规划](chapters/10-hybrid-optimization.md)
11. [Reflection：验证后修订](chapters/11-reflection.md)
12. [持久记忆](chapters/12-memory.md)
13. [Embedding 检索](chapters/13-embedding-retrieval.md)
14. [Context Engineering](chapters/14-context-engineering.md)
15. [Multi-Agent 协作](chapters/15-multi-agent.md)
16. [MCP 与浏览器工具](chapters/16-mcp-and-browser-tools.md)
17. [Agent 评估与数据隔离](chapters/17-agent-evaluation.md)
18. [DSPy 与 GEPA 优化](chapters/18-dspy-optimization.md)
19. [Reward 与 Policy Learning](chapters/19-reward-policy-learning.md)
20. [Agent Lightning 与生产工程](chapters/20-agent-lightning-production.md)

## 从哪里开始

- 先读第 1、2、6 章理解控制流和安全边界，再按策略章节对照实现。
- 每章“零费用 Lab”都在仓库 `backend/` 下执行；常见前置步骤见 [实验说明](labs/README.md)。默认 Lab 不读 Held-out Test、不访问模型 API、不请求真实旅行服务。
- 图片由 [build_diagrams.py](build_diagrams.py) 生成。每章都有不同的执行示意图；它们表达本项目当前边界，不是声称第三方服务内部实现。
- 可交付 PDF 是根据这些章节和图生成。PDF 输出位置由本次执行的工作区交付规则决定，不写入仓库。

## 证据基线

- 基线工程合并：PR #10 已正常合入，merge commit `8a8d18ced6f96445df1a832997555fc7fe633e2c`；精确主分支后续检查应另查，不把候选 CI 当作当前分支 CI。
- 本轮增量实现提交：`0c67fbbf242c91c3a2e9290ac9677c4737139393`，包含产品 Reflection、多智能体控制流、路线/天气只读观察、DSPy GEPA 运行器与教材。后续修订及 Gate E 模型/余额预检修复位于 `e68633c046f8c762b342bd499801f18eff101ea1`；隔离 PostgreSQL 全量后端回归 236 项通过，Ruff、mypy（54 个源码文件）和 Alembic schema check 均通过。
- 路线/天气：跟踪 runner 在干净 SHA `0c67fbbf242c91c3a2e9290ac9677c4737139393` 上各请求 OSRM 公共演示端点与 Open-Meteo 免费预报一次。最新结果为 FRESH、`ADVISORY_ONLY`，未进入求解器约束。
- DSPy/GEPA：官方 API 模型目录和只读余额预检通过，具体余额未留存或披露。b2 在提交 `171208bb70b0943ab5b25ad2304579e013cfb6c9` 上，以隔离账本、每 run/batch USD 0.10 上限完成 62 次请求。修正标签的 26 例验证基线和候选均为 0.9201，候选提示未改变；结论为无测得收益。b1 因标签泄漏和优化预算触顶仅作无效探索记录。完整结果见 closure 实验 JSON/CSV。
- 账本：旧研究数据库的累计费用值与历史 manifest 一致，但其中历史事件摘要无法通过当前 verifier；原库未被改写。新建隔离研究库从相同的校验过 manifest 导入后，DeepSeek/AWS 链均可验证；AWS 的 UNKNOWN 仍禁止 AWS 新调用。
- 学习：LinUCB 的三种子离线模拟没有学到超越固定 OR-Tools 基线的路由策略；Agent Lightning 做过原生 CPU rollout/event integration，但没有执行优化器、更新模型权重或训练模型。
- 外部研究硬门：人工盲测、真正 Held-out 独立评估、LLM 权重训练和 AWS 新调用仍未完成；AWS 既有未知用量需先由最终账单核清。
