#!/usr/bin/env python3
"""Build a standalone bilingual reader from a PDF and verified sentence pairs."""

import argparse
import base64
from dataclasses import dataclass
import io
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlsplit

try:
    import pymupdf
    from PIL import Image
except ImportError:
    sys.exit("需要 PyMuPDF 和 Pillow，请使用已有 PDF 环境，或在任务环境中安装这两个包。")

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "reader.html"
BLOCK_KINDS = {"heading", "text", "caption", "code", "algorithm-line"}


@dataclass
class Glyph:
    text: str
    box: pymupdf.Rect
    line: int


def normalized(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text).casefold() if ch.isalnum())


def page_lines(page):
    matrix = page.rotation_matrix
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    line_number = 0
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        lines = []
        for line in block.get("lines", []):
            glyphs = [
                Glyph(char["c"], pymupdf.Rect(char["bbox"]) * matrix, line_number)
                for span in line["spans"]
                for char in span["chars"]
            ]
            line_number += 1
            if glyphs:
                lines.append((pymupdf.Rect(line["bbox"]) * matrix, glyphs))
        if lines:
            yield pymupdf.Rect(block["bbox"]) * matrix, lines


def coordinates(box):
    return [round(v, 2) for v in box]


def inspect(pdf):
    return {
        "pages": [
            {
                "page": page.number + 1,
                "width": page.rect.width,
                "height": page.rect.height,
                "blocks": [
                    {
                        "bounds": coordinates(bounds),
                        "lines": [
                            {"bounds": coordinates(box), "text": "".join(ch.text for ch in glyphs)}
                            for box, glyphs in lines
                        ],
                    }
                    for bounds, lines in page_lines(page)
                ],
            }
            for page in pdf
        ]
    }


def readable(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 不能为空")
    return value.strip()


def identifier(value, label):
    text = readable(value, label)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", text):
        raise ValueError(f"{label} 使用字母开头，仅含字母、数字、下划线和连字符")
    return text


def rectangle(value, page, label):
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{label} 需要四个坐标")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in value):
        raise ValueError(f"{label} 的坐标必须是有限数")
    rect = pymupdf.Rect(value)
    if rect.is_empty or not page.rect.contains(rect):
        raise ValueError(f"{label} 超出第 {page.number + 1} 页或范围为空")
    return rect


def rect_list(raw, page):
    if not isinstance(raw, list) or not raw:
        raise ValueError("rects 至少包含一个非空矩形")
    return [coordinates(rectangle(box, page, "rects")) for box in raw]


def in_box(glyph, box):
    return box.x0 <= (glyph.box.x0 + glyph.box.x1) / 2 <= box.x1 and (
        box.y0 <= (glyph.box.y0 + glyph.box.y1) / 2 <= box.y1
    )


def line_rects(glyphs, page):
    lines = {}
    for glyph in glyphs:
        if not glyph.text.isspace():
            rect = glyph.box & page.rect
            if not rect.is_empty:
                if glyph.line in lines:
                    lines[glyph.line].include_rect(rect)
                else:
                    lines[glyph.line] = rect
    for rect in lines.values():
        inset = min(rect.height * .12, 1.4)
        rect.y0 += inset
        rect.y1 -= inset
    return [coordinates(rect) for rect in lines.values()]


class ParagraphLocator:
    """Match OCR-verified fragments only inside the given PDF paragraph."""

    def __init__(self, glyphs):
        self.glyphs = glyphs
        self.offsets = []
        keys = []
        for n, glyph in enumerate(glyphs):
            key = normalized(glyph.text)
            keys.append(key)
            self.offsets.extend([n] * len(key))
        self.text = "".join(keys)
        self.cursor = 0

    def match(self, fragment, page):
        key = normalized(readable(fragment, "source"))
        if not key:
            raise ValueError("source 没有可匹配字形，请提供 rects")
        start = self.text.find(key, self.cursor)
        if start < 0 or self.text.find(key, start + 1) >= 0:
            raise ValueError(f"找不到唯一匹配「{fragment[:72]}」，请核对 source 和 bounds，或提供 rects")
        self.cursor = start + len(key)
        first = self.offsets[start]
        last = self.offsets[self.cursor - 1] + 1
        while (
            last < len(self.glyphs)
            and self.glyphs[last].line == self.glyphs[last - 1].line
            and self.glyphs[last].text in ".,;:!?。，；：！？）)]”’"
        ):
            last += 1
        boxes = line_rects(self.glyphs[first:last], page)
        if not boxes:
            raise ValueError("匹配到的热区为空，请提供 rects")
        return boxes


def raster(page, scale, crop=None):
    pixels = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=crop, alpha=False)
    image = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)
    stream = io.BytesIO()
    image.save(stream, format="WEBP", lossless=True)
    return "data:image/webp;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def position(row, page):
    y = row.get("y")
    if not isinstance(y, (int, float)) or not 0 <= y < page.rect.height:
        raise ValueError("每行的 y 必须在页面内")
    return y


def row_payload(page, row, next_y, glyphs, scale, over):
    kind = row.get("kind")
    y = position(row, page)
    result = {"kind": kind, "y": y}
    if kind == "asset":
        crop = rectangle(row.get("crop"), page, "crop")
        label = readable(row.get("label"), "label")
        result.update(label=label, src=raster(page, scale, crop))
        if "sentence" in row:
            sentence = identifier(row["sentence"], "sentence")
            rects = rect_list(row.get("rects", [list(crop)]), page)
            over.append({"id": sentence, "r": rects, "text": label})
            result["sentence"] = sentence
        if "width" in row:
            width = row["width"]
            if isinstance(width, (int, float)) and 5 <= width <= 100:
                result["width"] = round(float(width), 2)
        return result
    if kind not in BLOCK_KINDS:
        raise ValueError(f"未知块类型 {kind!r}")
    result["id"] = identifier(row.get("id"), "块 id")
    parts = row.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError(f"{result['id']} 缺少 parts")
    default_bounds = [0, max(0, y - 2), page.rect.width, next_y]
    locator = None
    result["parts"] = []
    for part in parts:
        sentence = identifier(part.get("id"), "句子 id")
        text = part.get("source", "")
        try:
            if "rects" in part:
                rects = rect_list(part["rects"], page)
            else:
                if locator is None:
                    bounds = rectangle(row.get("bounds", default_bounds), page, "bounds")
                    locator = ParagraphLocator([ch for ch in glyphs if in_box(ch, bounds)])
                rects = locator.match(text, page)
            translated = readable(part.get("zh"), "zh")
        except ValueError as error:
            raise ValueError(f"{result['id']} / {sentence}：{error}") from error
        over.append({"id": sentence, "r": rects, "text": text or translated})
        result["parts"].append({"id": sentence, "zh": translated})
    return result


def build(pdf, plan, scale):
    records = plan.get("pages")
    if not isinstance(records, list) or len(records) != len(pdf):
        raise ValueError(f"pages 应与 PDF 的 {len(pdf)} 页逐页对应")
    title = readable(plan.get("title"), "title")
    url = plan.get("source_url", "")
    if url and (urlsplit(url).scheme not in {"http", "https"} or not urlsplit(url).netloc):
        raise ValueError("source_url 应为 http 或 https 链接")
    payload = {
        "title": title,
        "meta": plan.get("meta", ""),
        "sourceUrl": url,
        "sourceLang": plan.get("source_lang", "en"),
        "targetLang": plan.get("target_lang", "zh-CN"),
        "pages": [],
        "toc": [],
    }
    block_ids = set()
    for page, record in zip(pdf, records):
        rows = record.get("rows", [])
        align = record.get("align_rows", True)
        starts = [position(row, page) for row in rows]
        if align and starts != sorted(set(starts)):
            raise ValueError(f"第 {page.number + 1} 页的对齐行需要递增的 y；双栏重排可使用 align_rows: false")
        glyphs = [ch for _, lines in page_lines(page) for _, line in lines for ch in line]
        over = []
        translated_rows = []
        for i, row in enumerate(rows):
            next_y = starts[i + 1] if i + 1 < len(rows) else page.rect.height
            try:
                result = row_payload(page, row, next_y, glyphs, scale, over)
            except ValueError as error:
                raise ValueError(f"第 {page.number + 1} 页：{error}") from error
            block_id = result.get("id")
            if block_id:
                if block_id in block_ids or re.fullmatch(r"page-\d+", block_id):
                    raise ValueError(f"重复或保留的块 id：{block_id}")
                block_ids.add(block_id)
            translated_rows.append(result)
        payload["pages"].append({
            "src": raster(page, scale),
            "width": page.rect.width,
            "height": page.rect.height,
            "alignRows": align,
            "rows": translated_rows,
            "over": over,
        })
    for item in plan.get("toc", []):
        target = identifier(item.get("target"), "目录 target")
        if target not in block_ids:
            raise ValueError(f"目录目标不存在：{target}")
        payload["toc"].append({"label": readable(item.get("label"), "目录 label"), "target": target})
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "build"):
        command = sub.add_parser(name)
        command.add_argument("pdf", type=Path)
        if name == "build":
            command.add_argument("plan", type=Path)
            command.add_argument("--scale", type=float, default=2.55)
        command.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        with pymupdf.open(args.pdf) as pdf:
            if not pdf.is_pdf or pdf.needs_pass:
                raise ValueError("需要可读取的 PDF")
            if args.command == "inspect":
                content = json.dumps(inspect(pdf), ensure_ascii=False, indent=2)
            else:
                if not 1.2 <= args.scale <= 4:
                    raise ValueError("--scale 允许 1.2 至 4")
                plan = json.loads(args.plan.read_text(encoding="utf-8"))
                payload = build(pdf, plan, args.scale)
                encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                content = TEMPLATE.read_text(encoding="utf-8").replace("%%DATA%%", encoded.replace("<", "\\u003c"))
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as error:
        sys.exit(f"生成失败：{error}")
    args.output.write_text(content, encoding="utf-8")
    print(f"{len(payload['pages']) if args.command == 'build' else '版面'} → {args.output}")


if __name__ == "__main__":
    main()
