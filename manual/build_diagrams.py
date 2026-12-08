"""Render the textbook's 20 chapter-specific flow diagrams with Pillow."""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
DIAGRAMS = [
    ("Agent 闭环", [("请求", "规范化目标"), ("策略", "选择动作"), ("观察", "工具与状态"), ("验证", "保存或失败")]),
    ("LangGraph 与持久化", [("API", "创建 Run"), ("Graph", "节点与分支"), ("PostgreSQL", "业务 / checkpoint"), ("Resume", "同一 thread")]),
    ("Provider Adapter", [("Settings", "Provider 配置"), ("Adapter", "转换具体协议"), ("预算账本", "预留 / 结算"), ("Evidence", "脱敏与哈希")]),
    ("结构化结果校验", [("Provider", "JSON / schema"), ("Pydantic", "类型合法"), ("业务检查", "约束可行"), ("持久化", "保留失败项")]),
    ("工具与来源", [("注册表", "允许的动作"), ("Schema", "参数校验"), ("Provider", "只读查询"), ("Observation", "来源 / 时效")]),
    ("费用与恢复", [("预留", "项目 / Run / Batch"), ("请求", "operation key"), ("结算", "usage / response"), ("未知", "保留 UNKNOWN")]),
    ("Direct LLM", [("用户请求", "结构化约束"), ("模型", "完整候选"), ("Validator", "硬约束检查"), ("结果", "不做隐藏修复")]),
    ("ReAct", [("模型", "选择动作"), ("工具", "受限执行"), ("Observation", "返回事实"), ("条件边", "继续或结束")]),
    ("Plan-and-Execute", [("Planner", "列出步骤"), ("依赖检查", "拓扑顺序"), ("Executor", "逐项更新状态"), ("Revision", "有限重排")]),
    ("Live Route + Weather Planning", [("Providers", "OSRM / Open-Meteo"), ("Evidence", "来源 / 新鲜度 / 未知"), ("OR-Tools", "路线矩阵 + 天气风险"), ("Revision", "持久化 / 合格几何")]),
    ("Reflection", [("Validator", "记录失败项"), ("Revision", "反馈驱动候选"), ("Solver", "重新优化"), ("上限", "0 / 1 / 2 轮")]),
    ("Memory", [("写入", "类型 / 来源"), ("筛选", "启用 / 到期"), ("检索", "当前请求相关"), ("合并", "显式约束优先")]),
    ("Embedding Retrieval", [("文本", "本地向量"), ("相似度", "候选排序"), ("阈值", "Top-K 限制"), ("权限", "来源与时效")]),
    ("Context Engineering", [("请求", "目标与硬条件"), ("选择", "消息 / 记忆"), ("压缩", "预算内保真"), ("预览", "超限则拒绝")]),
    ("Multi-Agent", [("Supervisor", "分派角色"), ("Workers", "共享预算"), ("Merge", "合并证据"), ("Validator", "独立验收")]),
    ("MCP 与 Browser", [("Host", "用户授权"), ("Client", "能力发现"), ("Server", "工具 / 资源"), ("边界", "副作用拦截")]),
    ("Evaluation", [("冻结数据", "split / SHA"), ("执行", "策略轨迹"), ("评分", "独立指标"), ("结论", "保留限制")]),
    ("DSPy + GEPA", [("TRAIN", "构造示例"), ("GEPA", "有界候选"), ("VALIDATION", "冻结后检查"), ("HELD-OUT", "最后一次解封")]),
    ("Policy Learning", [("上下文 x", "可用特征"), ("Router", "选择动作"), ("执行", "新鲜结果"), ("Reward", "更新策略")]),
    ("Agent Lightning", [("Agent", "产生 rollout"), ("Collector", "记录事件"), ("Optimizer", "本项目未执行"), ("Weights", "未更新")]),
]
DIAGRAM_SLUGS = [
    "agent-loop", "graph-persistence", "provider-adapter", "structured-validation",
    "tool-evidence", "reliability-ledger", "direct-llm", "react-loop", "plan-execute",
    "hybrid-solver", "reflection", "memory", "embedding", "context", "multi-agent",
    "mcp-browser", "evaluation", "dspy-gepa", "policy-learning", "lightning-production",
]


def font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windows = Path("C:/Windows/Fonts")
    candidate = windows / ("msyhbd.ttc" if bold else "msyh.ttc")
    if candidate.exists():
        return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default()


def wrap(text: str, draw: ImageDraw.ImageDraw, chosen_font: ImageFont.ImageFont, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for char in text:
        if draw.textbbox((0, 0), current + char, font=chosen_font)[2] <= width:
            current += char
        else:
            if current:
                lines.append(current)
            current = char
    if current:
        lines.append(current)
    return lines


def render(index: int, title: str, nodes: list[tuple[str, str]]) -> None:
    width, height = 1440, 390
    image = Image.new("RGB", (width, height), "#f4f7fb")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 20, width - 24, height - 20), radius=26, fill="#ffffff", outline="#dbe4ef", width=2)
    draw.text((54, 40), f"VOYAGEMIND  /  {index:02d}", font=font(18, bold=True), fill="#52708d")
    draw.text((54, 72), title, font=font(32, bold=True), fill="#12263a")
    left, right, gap = 54, width - 54, 72
    node_width = int((right - left - gap * (len(nodes) - 1)) / len(nodes))
    node_top, node_bottom = 168, 318
    palette = ["#e7f2ff", "#e9f7f3", "#fff2da", "#f0ebff"]
    for i, (heading, body) in enumerate(nodes):
        x0 = left + i * (node_width + gap)
        x1 = x0 + node_width
        draw.rounded_rectangle((x0, node_top, x1, node_bottom), radius=18, fill=palette[i % len(palette)], outline="#b9c9d9", width=2)
        heading_font = font(25, bold=True)
        body_font = font(19)
        heading_lines = wrap(heading, draw, heading_font, node_width - 32)
        body_lines = wrap(body, draw, body_font, node_width - 32)
        y = node_top + 26
        for line in heading_lines[:2]:
            draw.text((x0 + 16, y), line, font=heading_font, fill="#17324d")
            y += 34
        y += 6
        for line in body_lines[:2]:
            draw.text((x0 + 16, y), line, font=body_font, fill="#425a70")
            y += 28
        if i < len(nodes) - 1:
            sx = x1 + 12
            ex = x1 + gap - 14
            cy = (node_top + node_bottom) // 2
            draw.line((sx, cy, ex, cy), fill="#2d6683", width=4)
            draw.polygon([(ex, cy), (ex - 12, cy - 9), (ex - 12, cy + 9)], fill="#2d6683")
    draw.text((54, 340), "每一步均应可观察、受限、可复查；示意图不扩展产品当前能力。", font=font(16), fill="#62778b")
    image.save(ROOT / "diagrams" / f"{index:02d}-{DIAGRAM_SLUGS[index - 1]}.png", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only verify all 20 diagram definitions")
    args = parser.parse_args()
    if len(DIAGRAMS) != 20 or len(DIAGRAM_SLUGS) != 20:
        raise SystemExit(f"Expected 20 diagram definitions and names, got {len(DIAGRAMS)} / {len(DIAGRAM_SLUGS)}")
    if args.check:
        print("20 chapter diagrams are defined.")
        return
    output = ROOT / "diagrams"
    output.mkdir(parents=True, exist_ok=True)
    for index, (title, nodes) in enumerate(DIAGRAMS, start=1):
        render(index, title, nodes)
    print(f"Rendered {len(DIAGRAMS)} diagrams to {output}")


if __name__ == "__main__":
    main()
