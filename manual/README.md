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
- 本轮增量目标：产品 Reflection、多智能体控制流、路线/天气只读观察、DSPy GEPA 运行器以及教材。运行器合约、应用测试与静态检查已通过；任何后续提交都必须重新检查。
- 路线/天气：一次 OSRM 公共演示端点与一次 Open-Meteo 免费预报请求成功。结果以 `ADVISORY_ONLY` 保存；它们还不是把实时距离、天气风险写入求解器的端到端行程验证。
- DSPy/GEPA：实际优化依赖提交后的清洁 Source SHA、专用预算账本、USD 0.20 实时只读余额余量预检和已登记的 USD 0.10 单次上限。执行前提不满足就保持 `NOT_EXECUTED`。
- 学习：LinUCB 的三种子离线模拟没有学到超越固定 OR-Tools 基线的路由策略；Agent Lightning 做过原生 CPU rollout/event integration，但没有执行优化器、更新模型权重或训练模型。
- 外部研究硬门：人工盲测、真正 Held-out 独立评估、LLM 权重训练和 AWS 新调用仍未完成；AWS 既有未知用量需先由最终账单核清。
