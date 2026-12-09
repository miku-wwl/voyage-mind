"""Build the source-grounded VoyageMind AI Agent Engineering Masterclass PDF."""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COURSE = Path(__file__).resolve().parent
APP_SHA = "78c1bb2f0093e4fb74411adb1cee2bfa43552d10"
VOLUMES = [
    COURSE / "volumes" / "01-foundations-runtime.md",
    COURSE / "volumes" / "02-planning-reasoning.md",
    COURSE / "volumes" / "03-memory-multiagent.md",
    COURSE / "volumes" / "04-research-engineering.md",
    COURSE / "volumes" / "05-learning-deployment.md",
    COURSE / "volumes" / "06-capstone-evidence.md",
]
APPENDICES = [
    COURSE / "SOURCE_CODE_ATLAS.md",
    COURSE / "LEARNING_LABS.md",
    COURSE / "AI_AGENT_INTERVIEW_WORKBOOK.md",
    COURSE / "ADVANCED_TRAINING_ROADMAP.md",
]
EXPECTED_CHAPTERS = set(range(1, 25))


def git_text(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def build(output: Path) -> None:
    tag_sha = git_text("rev-parse", "v2.0.0")
    if tag_sha != APP_SHA:
        raise SystemExit(f"v2.0.0 source mismatch: {tag_sha}")
    if git_text("status", "--porcelain"):
        raise SystemExit("A clean committed checkout is required for a reproducible learning release.")

    chapters: set[int] = set()
    sections: list[str] = []
    for volume_index, path in enumerate(VOLUMES):
        text = path.read_text(encoding="utf-8")
        chapters.update(int(number) for number in re.findall(r"^# Chapter (\d{2})\b", text, re.M))
        text = text.replace("(../../../manual/diagrams/", "(manual/diagrams/")
        if volume_index > 0:
            text = re.sub(
                r"(?m)^(# Volume [IVXLCDM]+ — .+)$",
                r'<div class="chapter-break"></div>\n\n\1',
                text,
                count=1,
            )
        first_chapter = [True]

        def chapter_break(match: re.Match[str]) -> str:
            if first_chapter[0]:
                first_chapter[0] = False
                return match.group(1)
            return '<div class="chapter-break"></div>\n\n' + match.group(1)

        text = re.sub(r"(?m)^(# Chapter \d{2} .+)$", chapter_break, text)
        sections.append(text)
    if chapters != EXPECTED_CHAPTERS:
        raise SystemExit(f"Expected chapters 01-24; found {sorted(chapters)}")

    if any(not path.is_file() for path in APPENDICES):
        missing = [str(path) for path in APPENDICES if not path.is_file()]
        raise SystemExit(f"Missing learning appendix files: {missing}")
    for path in APPENDICES:
        sections.append('<div class="chapter-break"></div>\n\n' + path.read_text(encoding="utf-8"))

    markdown = ROOT / "work" / "masterclass" / "VoyageMind_AI_Agent_Engineering_Masterclass_CN.md"
    html = markdown.with_suffix(".html")
    markdown.parent.mkdir(parents=True, exist_ok=True)
    learning_sha = git_text("rev-parse", "HEAD")
    front = f"""---
title: "VoyageMind — AI Agent Engineering Masterclass"
subtitle: "From LLM Tool Calling to Planning, Evaluation, Optimization and Agent Learning"
author: "VoyageMind Research Project"
date: "2026-12-09"
lang: zh-CN
---

**应用源码基线：** v2.0.0 / {APP_SHA}。<br>
**学习材料源码提交：** {learning_sha}。<br>
本书包含 24 章、源码图谱、16 个零费用 Lab、60 道面试题、作品集讲稿和高级训练计划。Lab 的新执行、离线回放、历史真实证据和模拟结果分别标识。

> Fixture 与模拟结果不代表真实旅行数据；保存的 live observation 是历史快照；Agent Lightning rollout 不等于模型训练。研究结论只适用于注明的数据、模型和协议。

"""
    markdown.write_text(front + "\n\n".join(sections), encoding="utf-8", newline="\n")

    image_paths = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", markdown.read_text(encoding="utf-8"))
    missing_images = [item for item in image_paths if not (ROOT / item).is_file()]
    if missing_images:
        raise SystemExit(f"Missing source diagrams: {missing_images}")
    if len(image_paths) != 22:
        raise SystemExit(f"Expected 22 original and supplementary diagrams, found {len(image_paths)}")

    subprocess.run(
        [
            "pandoc",
            str(markdown),
            "--from=markdown+tex_math_dollars+raw_html",
            "--to=html5",
            "--standalone",
            "--toc",
            "--toc-depth=1",
            "--metadata=lang:zh-CN",
            f"--css={ROOT / 'manual' / 'textbook.css'}",
            f"--css={COURSE / 'masterclass.css'}",
            f"--resource-path={ROOT}",
            "--embed-resources",
            "--output",
            str(html),
        ],
        cwd=ROOT,
        check=True,
    )

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    helper = COURSE / "print_masterclass.cjs"
    subprocess.run(
        ["node", str(helper), str(html), str(output)],
        cwd=ROOT,
        check=True,
    )
    print(f"APP_SOURCE_SHA={APP_SHA}")
    print(f"LEARNING_SOURCE_SHA={learning_sha}")
    print(f"MARKDOWN={markdown}")
    print(f"HTML={html}")
    print(f"PDF={output}")
    print(f"PDF_BYTES={output.stat().st_size}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True, type=Path)
    args = parser.parse_args()
    build(args.pdf)


if __name__ == "__main__":
    main()
