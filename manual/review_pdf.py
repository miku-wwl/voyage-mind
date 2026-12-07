"""Render every PDF page and create labelled contact sheets for visual review."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _font(size: int) -> ImageFont.ImageFont:
    candidate = Path("C:/Windows/Fonts/arial.ttf")
    return ImageFont.truetype(str(candidate), size) if candidate.exists() else ImageFont.load_default()


def review(pdf: Path, output: Path) -> dict[str, object]:
    pdf = pdf.resolve()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    info = subprocess.run(
        ["pdfinfo", str(pdf)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    ).stdout
    match = re.search(r"^Pages:\s+(\d+)\s*$", info, re.MULTILINE)
    if match is None:
        raise RuntimeError("pdfinfo did not report a page count.")
    expected_pages = int(match.group(1))
    page_dir = output / "pages"
    page_dir.mkdir(exist_ok=True)
    subprocess.run(
        ["pdftoppm", "-png", "-r", "80", str(pdf), str(page_dir / "page")],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    pages = sorted(page_dir.glob("page-*.png"), key=lambda item: int(re.search(r"-(\d+)\.png$", item.name).group(1)))
    if len(pages) != expected_pages:
        raise RuntimeError(f"Rendered {len(pages)} pages but PDF reports {expected_pages}.")

    thumb_width, thumb_height, label_height = 310, 439, 32
    cols, rows = 4, 3
    margin, gap = 16, 12
    per_sheet = cols * rows
    sheets: list[str] = []
    for offset in range(0, len(pages), per_sheet):
        batch = pages[offset : offset + per_sheet]
        sheet_width = margin * 2 + cols * thumb_width + (cols - 1) * gap
        sheet_height = margin * 2 + rows * (thumb_height + label_height) + (rows - 1) * gap
        canvas = Image.new("RGB", (sheet_width, sheet_height), "#e8edf3")
        draw = ImageDraw.Draw(canvas)
        for index, page_path in enumerate(batch):
            row, col = divmod(index, cols)
            x = margin + col * (thumb_width + gap)
            y = margin + row * (thumb_height + label_height + gap)
            with Image.open(page_path) as original:
                page_image = original.convert("RGB")
                page_image.thumbnail((thumb_width, thumb_height))
                canvas.paste(page_image, (x, y))
            draw.text((x + 4, y + thumb_height + 5), f"Page {offset + index + 1}", fill="#18314a", font=_font(18))
        sheet_path = output / f"contact-{offset // per_sheet + 1:02d}.png"
        canvas.save(sheet_path, optimize=True)
        sheets.append(str(sheet_path))
    result: dict[str, object] = {
        "pdf": str(pdf),
        "page_count": expected_pages,
        "rendered_page_count": len(pages),
        "render_dpi": 80,
        "contact_sheets": sheets,
    }
    (output / "review.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(review(args.pdf, args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
