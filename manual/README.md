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

- 本教材对应 VoyageMind v2.0.0 稳定产品范围。正式发布 Tag、合并后的 main SHA、精确 GitHub CI、OCI Digest 与公开附件校验值以 GitHub Release 中的 `FINAL_PUBLICATION_RECORD.json` 与 `SHA256SUMS.txt` 为准；PDF 首页的源码 revision 来自实际构建 commit。
- Gate E 新协议 V8–V11 已产生新的低 N live evidence。四策略新鲜任务比较中 Direct 4/6，Sequential、Supervisor 与 Parallel 各 6/6；Supervisor 的调用数与延迟较高。V5 历史部分失败仍保留，未重放；V9 记忆任务含答案线索，不作因果解释。详细批次、成本与限制以 `closure-2026-12-08` 下协议和结果 JSON 为准。
- Reflection 自然错误试点为 8/8 首轮通过、0/8 自然错误，因此不能估计修复收益。DSPy/GEPA 修正标签的真实 API 试点基线和候选均为 0.9201、候选未变；Agent Lightning 1.0.3 完成一条本地 native controller live rollout，但不满足训练条件。LinUCB V3 与新鲜经验引导都只是 CPU 合成策略实验；后者没有相对收益。
- 新鲜 OSRM route matrix 被传入 OR-Tools，改变一例驾驶上限的可行性；一条合格 route geometry 被保存。Open-Meteo 的 city-day forecast 改变一次持久化重规划。二者都不是实时交通、正式天气警报、活动营业或全行程验证。
- 前瞻 V1.1 生成评估为 24/24 确定性求解器正确并通过独立约束证明；不是 live LLM 泛化或人工盲评。公开 held-out split 曾被 fixture/确定性产品回归读取，不能再称为封存或盲测材料。
- 历史 DeepSeek 导入文件继续按 `CUMULATIVE_USAGE_IMPORT_MANIFEST.json` 的原字节哈希保存。当前累计用量单独保存在 `DEEPSEEK_MODEL_USAGE_LEDGER_CURRENT.json` 并与隔离 PostgreSQL 账本对照，避免改写一次性历史导入来源。
- 最终源与研究状态、路线天气证据、策略学习、AGL rollout、前瞻评估、账目和外部条件分列记录；`v2.0.0` 不因工程测试通过而自动发布。
- 冻结候选后的六任务 live prospective 配对评估已完成：Direct 与 Hybrid 均为 6/6、无硬约束违规，并正确识别 3 项不可行；总计 6 次 DeepSeek API 请求、USD 0.003766 token 用量估算。它是小样本、有界试点；Hybrid 不可行结果没有单独 typed unknown-preservation 评分。详细指标和终止门禁见 `research/results/final-freeze-2026-12-08/`。
- 正式发布的 PDF 与完整研究 ZIP 可从 [VoyageMind v2.0.0 GitHub Release](https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0) 下载；发布附件的 SHA-256 与来源信息列于同一 Release。按 `build_textbook.py` 本地构建的文件只在被上传并通过下载校验后才算公开附件。
