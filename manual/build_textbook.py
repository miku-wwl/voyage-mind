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
        "| Reflection | Runtime 已实现；8 个新 DeepSeek 候选均通过独立 Validator，0 个自然错误 | 样本内没有修复机会；不能估计自然错误率或修订收益 |",
        "| Memory / Embedding / Context | Gate E V8–V11 完成低 N live 验证；V10 无提示线索下结构化、Hybrid 相关检索与结构化压缩成功 | 同一任务中词法、Embedding 与 Hybrid Full History 未成功；V9 含答案线索，不作因果解释 |",
        "| Multi-Agent | 新鲜 6 任务比较中 Sequential、Supervisor、Parallel 均 6/6，Direct 4/6 | Supervisor 共 48 次调用、USD 0.016469、平均 6.9255 秒；Parallel 18 次、USD 0.004877、平均 2.1833 秒；低 N 且各臂能力不完全相同 |",
        "| DSPy / GEPA | 有界真实 API 优化试点已执行 | 修正标签后 26 例基线/候选均为 0.9201，候选提示未变；没有测得收益，也没有权重更新 |",
        "| CPU policy learning | LinUCB V3 在 80 个新 seed 模拟任务上优于固定路由器；新经验引导 80 任务未增益 | 仅为确定性 CPU 模拟；不代表 live LLM 策略或模型权重训练 |",
        "| Agent Lightning | AGL 1.0.3 原生本地控制器完成 1 次 DeepSeek tool rollout、3 次工具调用和 1 个独立 reward | rollout 非训练；没有 optimizer step、权重更新或 GPU 优化 |",
        "| Route/weather | OSRM 矩阵进入 OR-Tools 并改变 120 分钟案例可行性；Open-Meteo 预报改变一次天气重规划并保存新 revision | 一例接受研究；天气按 city-day 风险，路线不是实时交通保证；geometry 只在资格满足时请求 |",
        "| 前瞻评估 | 确定性求解器挑战 24/24 通过；冻结候选后的六任务 DeepSeek 试点中 Direct 与 Hybrid 均 6/6、0 项硬约束违规，并正确识别 3 项不可行 | live 试点只含 6 项固定协议任务；同一模型别名与保存路线快照，Hybrid 不单独评分不可行输出的 typed unknown 字段；不是广泛泛化或人工盲评 |",
        "| 预算与发布 | DeepSeek 累计 555 次 API 请求（请求数不是独立任务数），token 估算 USD 0.318936 / USD 1.00；最终 live 试点 USD 0.003766 | 估算不是交易账单；AWS 历史 UNKNOWN USD 0.011583 待核实。VoyageMind v2.0.0 稳定产品范围已批准；原始完整研究范围仍为 PARTIAL_GO |",
        "| MCP / Browser | 六工具只读 MCP Server 与 loopback 合成网站 Browser tool 已实现 | 没有通用 MCP Host/Client 或面向任意网站的自主 Browser Agent |",
        "| Blind evaluation / LLM training | 独立盲评和 Agent Lightning/LLM 训练未执行；官方 AGL 训练路径依赖 VERL/vLLM GPU 栈 | 需要独立评审者、未公开答案的新任务，以及经授权的 GPU/训练环境 |",
        "",
        "## 发布与冻结状态",
        "",
        "VoyageMind v2.0.0 稳定产品范围经所有者批准。正式发布源码、Tag、main CI、OCI 镜像 Digest 与公开附件 SHA-256 以 GitHub Release 中的 FINAL_PUBLICATION_RECORD.json 和 SHA256SUMS.txt 为准；PDF 首页记录其实际构建源码 revision。原始完整研究范围仍为 PARTIAL_GO：Agent Lightning 原生优化、GPU 级 LLM 权重训练和独立盲评尚未执行；AWS 历史账单仍待单独核对。",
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
