# 第 16 章　MCP 与 Browser Tools

## 原理、动机与图

MCP 约定 Host、Client、Server 之间发现能力、读取资源和调用工具的消息格式；它解决连接接口差异，不替代权限设计。浏览器工具还要处理页面提示注入、导航范围、登录数据、表单提交与购买等副作用，必须将只读和写入动作分开授权。

![Host 与外部 MCP Server 的信任边界](../diagrams/16-mcp-browser.png)

## VoyageMind 的实际边界

VoyageMind 有一个 MCP Server，发现六个有界旅行工具：静态地点、模拟路线、live place search、live route、天气和模拟网站浏览。Live 工具都标成只读；外部来源标注 open-world。Browser tool 只允许显式 allowlist 的 loopback HTTP 网站，用隔离 Playwright context 访问本地合成旅行站点；它不是任意互联网 Browser Agent。项目还没有通用 MCP Host/Client 来驱动线上模型完成自主网页任务。

源码：`backend/app/mcp_server.py`、`backend/app/tools/browser_control.py`、`backend/app/tools/browser_site.py`、`backend/tests/test_mcp_server.py`、`backend/tests/test_browser_control.py`。

## 代码导读

阅读 MCP tool annotations、`OPEN_WORLD_READ_ONLY` 和 `ControlledTravelBrowser` 的 loopback/origin 验证。对照 MCP 的“发现 → 调用 → 结果”与 VoyageMind 固定的六个工具。浏览器实验固定本地 fixture，且下载被禁用；这不证明浏览器代理对外部网页安全。

## 零费用 Lab

运行 `uv run pytest -q tests/test_mcp_server.py tests/test_browser_control.py`，核对 live tool 只读注解、参数范围、来源标记与非 loopback 拒绝测试。所有网页访问仅命中本地 fixture。

## 证据、失败与适用范围

MCP discovery 与工具结构化来源有合约测试；loopback browser tool 有 Playwright fixture 测试。其 live travel tools 仍只单次 smoke 或 mock 验证。MCP 适合标准化工具连接；浏览器代理适合网站没有稳定 API 且任务经过确认的场景，不适合无确认订票、付款或账号设置。

**参考**：[MCP 架构](https://modelcontextprotocol.io/docs/learn/architecture)、[MCP 工具规范](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)、[OWASP LLM Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)。
