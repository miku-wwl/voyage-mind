"""Assemble chapter Markdown and produce a Chinese PDF with Pandoc and local Chromium."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "manual"
CHAPTERS = MANUAL / "chapters"
CHAPTER_FILES = sorted(CHAPTERS.glob("[0-9][0-9]-*.md"))


def build(output: Path) -> None:
    if len(CHAPTER_FILES) != 20:
        raise SystemExit(f"Expected 20 chapters; found {len(CHAPTER_FILES)}")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = ROOT / "work" / "textbook-build"
    scratch.mkdir(parents=True, exist_ok=True)
    merged = ROOT / "work" / "VoyageMind_AI_Agent_Engineering.md"
    html = ROOT / "work" / "VoyageMind_AI_Agent_Engineering.html"
    source_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()
    )
    body = [
        "\n".join(
            [
                "---",
                'title: "VoyageMind — AI Agent Engineering"',
                'subtitle: "Planning, Evaluation, Optimization and Learning"',
                'author: "VoyageMind Research Project"',
                'date: "2026-12-08"',
                "lang: zh-CN",
                "---",
            ]
        ),
        "",
        "**源码驱动的中文教材｜版本 1.0｜研究状态截至 2026-12-08**",
        "",
        "> 本书区分离线代码验证、真实 API 观察、研究未执行和外部阻塞。章节中的项目结论只适用于注明的数据、模型与运行协议。Fixture 不代表真实模型性能；实时路线/天气观察不等于通过现实行程验证；Agent Lightning rollout 不等于模型训练。",
        "",
        f"**源码 revision**：`{source_sha}`。工作树状态：`{'DIRTY' if dirty else 'CLEAN'}`。",
        "",
        "# 阅读路径",
        "",
        "先读第 1–6 章掌握基础控制流、工具和费用治理，再选择策略、记忆、多智能体与研究章节。所有 Lab 默认不调用付费模型，不读取 Held-out Test。PDF 内目录与书签可用于跳转。",
        "",
        "# 研究状态速览",
        "",
        "| 技术 | 本项目状态 | 可支持的结论 |",
        "|---|---|---|",
        "| Direct / ReAct / Plan-and-Execute / Hybrid | 已有实现与历史真实模型试验；样本量有限 | 仅可报告各自保存的协议与结果，不做普遍胜负判断 |",
        "| Reflection | 产品控制流已实现；禁用轮数回归已加；历史 seeded repair | Fixture 控制流不等于模型泛化 |",
        "| Memory / Embedding / Context | 记忆管理与预览 API；本地 ONNX 与小型合成离线诊断；Gate E live 研究 partial | 预览目前未自动注入普通规划 Run；retrieval 诊断不可替代真实用户质量评估 |",
        "| Multi-Agent | 离线 supervisor/sequential/parallel 控制流实现；历史 live supervisor 失败 | 当前无完整 live 比较结论 |",
        "| DSPy / GEPA | 有界真实 API 优化试点已执行 | 修正标签后 26 例基线/候选均为 0.9201，候选提示未变；没有测得收益，也没有权重更新 |",
        "| CPU policy learning | 三种子公开 Development 模拟；无相对提升 | 仅为小型确定性离线负结果 |",
        "| Agent Lightning | CPU 本机 rollout/event integration pass | optimizer 与模型权重训练未执行 |",
        "| Route/weather | 一次 OSRM + Open-Meteo 只读 smoke；产品观察独立显示 | 尚非实时数据驱动求解或端到端 itinerary 验证 |",
        "| MCP / Browser | 六工具只读 MCP Server 与 loopback 合成网站 Browser tool 已实现 | 没有通用 MCP Host/Client 或面向任意网站的自主 Browser Agent |",
        "| Blind evaluation / LLM training | 未执行 | 总体 v2.0.0 研究目标未满足 |",
        "",
    ]
    for chapter_path in CHAPTER_FILES:
        content = chapter_path.read_text(encoding="utf-8")
        content = content.replace("../diagrams/", "../manual/diagrams/")
        body.append('<div class="chapter-break"></div>')
        body.append(content.strip())
        body.append("")
    merged.write_text("\n\n".join(body), encoding="utf-8")
    command = [
        "pandoc",
        str(merged),
        "--from=markdown+smart",
        "--to=html5",
        "--standalone",
        "--toc",
        "--toc-depth=1",
        "--number-sections",
        f"--resource-path={ROOT}",
        "--css=../manual/textbook.css",
        "--metadata=lang:zh-CN",
        "-o",
        str(html),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    renderer = MANUAL / "print_textbook.cjs"
    import os

    environment = os.environ.copy()
    environment["VOYAGEMIND_PLAYWRIGHT_MODULE"] = str(ROOT / "frontend" / "node_modules" / "playwright")
    subprocess.run(["node", str(renderer), str(html), str(output)], cwd=ROOT, env=environment, check=True)
    if not output.is_file() or output.stat().st_size < 100_000:
        raise SystemExit("PDF generation did not produce the expected non-trivial deliverable.")
    print(f"Generated {output} ({output.stat().st_size} bytes) from {len(CHAPTER_FILES)} chapters")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path, help="absolute output path for the user-facing PDF")
    args = parser.parse_args()
    build(args.output)


if __name__ == "__main__":
    main()
