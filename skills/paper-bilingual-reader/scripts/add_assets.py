#!/usr/bin/env python3
"""Add original figure/table/equation crops to a reader plan.

Usage: python3 add_assets.py paper.pdf plan.json -o plan-assets.json
The plan must already contain pages/rows/parts. Assets are inserted in reading
order and duplicate formula text rows are removed when a crop replaces them.
"""
import argparse
import json
import math
import re

import fitz

MATH_FONT = re.compile(
    r"(CMMI|CMSY|CMEX|MSAM|MSBM|NewTXMI|txmia|txex|txsys|STIXMath|Symbol|Math)", re.I
)
MATH_CHAR = re.compile(r"[=∼≈≜∑∈≥≤→←∂∇αβγλμσθπ]")
MONO_FONT = re.compile(r"(Mono|Courier|Inconsolata|Code)", re.I)


def inter_area(a, b):
    x0, y0 = max(a.x0, b.x0), max(a.y0, b.y0)
    x1, y1 = min(a.x1, b.x1), min(a.y1, b.y1)
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def area(r):
    return max(0.0, r.width) * max(0.0, r.height)


def text_blocks(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        text = " ".join("".join(s["text"] for s in l["spans"]) for l in b["lines"]).strip()
        if not text:
            continue
        fonts = {s["font"] for l in b["lines"] for s in l["spans"]}
        sizes = [s["size"] for l in b["lines"] for s in l["spans"]]
        out.append({"rect": fitz.Rect(b["bbox"]), "text": text, "fonts": fonts,
                    "size": max(sizes) if sizes else 0})
    return out


def caption_rects(plan_page):
    return [fitz.Rect(row["bounds"]) for row in plan_page["rows"] if row.get("kind") == "caption"]


def overlaps_any(r, rects, ratio=0.5):
    return any(inter_area(r, q) > ratio * min(area(r), area(q)) for q in rects)


def merge_rects(rects, gap=12):
    rects = [fitz.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out = []
        while rects:
            r = rects.pop()
            merged = True
            while merged:
                merged = False
                for i, q in enumerate(rects):
                    grown = fitz.Rect(r.x0 - gap, r.y0 - gap, r.x1 + gap, r.y1 + gap)
                    if grown.intersects(q):
                        r = r | q
                        rects.pop(i)
                        merged = True
                        changed = True
                        break
            out.append(r)
        rects = out
    return rects


def trim_caption(rect, caps):
    r = fitz.Rect(rect)
    for cap in caps:
        x_overlap = min(r.x1, cap.x1) - max(r.x0, cap.x0)
        if x_overlap > 0.5 * min(r.width, cap.width):
            if -4 <= cap.y0 - r.y1 <= 10:
                r.y1 = min(r.y1, cap.y0 - 1)
            if -2 <= r.y0 - cap.y1 <= 8:
                r.y0 = max(r.y0, cap.y1 + 1)
        if inter_area(r, cap) > 0.2 * area(cap):
            if cap.y0 > r.y0 + r.height * 0.5:
                r.y1 = min(r.y1, cap.y0 - 2)
            elif cap.y1 < r.y0 + r.height * 0.5:
                r.y0 = max(r.y0, cap.y1 + 2)
            elif cap.x0 > r.x0 + r.width * 0.5:
                r.x1 = min(r.x1, cap.x0 - 2)
            elif cap.x1 < r.x0 + r.width * 0.5:
                r.x0 = max(r.x0, cap.x1 + 2)
    return r


def has_prose_inside(r, blocks):
    covered, prose = 0.0, 0
    for b in blocks:
        ia = inter_area(r, b["rect"])
        if ia <= 0.2 * area(b["rect"]):
            continue
        covered += ia
        if len(b["text"]) >= 80:
            words = b["text"].split()
            numeric = sum(1 for w in words if re.fullmatch(r"[\d.,%$+\-–—()]+", w))
            if not (words and numeric / len(words) >= 0.25) and b["text"].count("%") < 2:
                prose += 1
    return prose >= 1 and covered / max(1.0, area(r)) > 0.45


def detect(page, plan_page):
    W, H = page.rect.width, page.rect.height
    caps = caption_rects(plan_page)
    text_rows = [fitz.Rect(row["bounds"]) for row in plan_page["rows"]
                 if row.get("kind") in ("heading", "text")] if page.number == 0 else []
    blocks = text_blocks(page)
    assets = []

    # vector figures/tables/layout blocks
    try:
        clusters = page.cluster_drawings() or []
    except Exception:
        clusters = []
    for raw in clusters:
        r = fitz.Rect(raw)
        if r.width < 50 or r.height < 18 or area(r) < 1500:
            continue
        if r.y1 < 70 or r.y0 > H - 60:
            continue
        r = trim_caption(r, caps)
        if r.width < 50 or r.height < 15:
            continue
        if has_prose_inside(r, blocks):
            continue
        if text_rows and any(inter_area(r, tr) > 0.2 * area(tr) for tr in text_rows):
            continue
        if r.height < 32:
            inside = [b for b in blocks if inter_area(r, b["rect"]) > 0.3 * area(b["rect"])]
            if inside and all(any(MONO_FONT.search(f) for f in b["fonts"]) for b in inside):
                continue
        if any(inter_area(r, q) > 0.6 * min(area(r), area(q)) for q in [a["rect"] for a in assets]):
            continue
        assets.append({"rect": r, "label": "原版图形（PDF 裁图）"})

    # raster images not already covered by a vector cluster
    imgs = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 1:
            continue
        r = fitz.Rect(b["bbox"])
        if r.width >= 40 and r.height >= 25 and area(r) >= 1500:
            imgs.append(r)
    for r in merge_rects(imgs, gap=10):
        r = trim_caption(r, caps)
        if r.width < 40 or r.height < 20:
            continue
        if has_prose_inside(r, blocks):
            continue
        if text_rows and any(inter_area(r, tr) > 0.2 * area(tr) for tr in text_rows):
            continue
        if any(inter_area(r, q) > 0.5 * min(area(r), area(q)) for q in [a["rect"] for a in assets]):
            continue
        assets.append({"rect": r, "label": "原版插图（PDF 裁图）"})

    # display equations: group adjacent math blocks
    fig_zones = []
    for a in assets:
        r = a["rect"]
        if r.width > W * 0.25:
            fig_zones.append(fitz.Rect(W * 0.06, r.y0 - 12, W * 0.94, r.y1 + 12))
        else:
            fig_zones.append(fitz.Rect(r.x0 - 18, r.y0 - 18, r.x1 + 18, r.y1 + 18))
    math_blocks = []
    for b in blocks:
        text = b["text"]
        fonts = b["fonts"]
        words = text.split()
        if len(words) > 22 or b["rect"].height > 45:
            continue
        if any(MONO_FONT.search(f) for f in fonts):
            continue
        alpha = sum(c.isalpha() for c in text) / max(1, len(text))
        lower = len(re.findall(r"\b[a-z]{3,}\b", text))
        numeric = sum(1 for w in words if re.fullmatch(r"[\d.,%$+\-–—()]+", w))
        if alpha >= 0.62 or lower > 4:
            continue
        if not MATH_FONT.search(" ".join(fonts)) or not MATH_CHAR.search(text):
            continue
        if words and numeric / len(words) > 0.25:
            continue
        if text.count("%") >= 2:
            continue
        cx, cy = (b["rect"].x0 + b["rect"].x1) / 2, (b["rect"].y0 + b["rect"].y1) / 2
        if any(z.x0 <= cx <= z.x1 and z.y0 <= cy <= z.y1 for z in fig_zones):
            continue
        if overlaps_any(b["rect"], [a["rect"] for a in assets], 0.5):
            continue
        math_blocks.append(b["rect"])

    groups = []
    for r in sorted(math_blocks, key=lambda x: (x.y0, x.x0)):
        placed = False
        for g in groups:
            x_overlap = min(g.x1, r.x1) - max(g.x0, r.x0)
            vgap = max(g.y0, r.y0) - min(g.y1, r.y1)
            if (inter_area(g, r) > 0.0 and min(g.y1, r.y1) - max(g.y0, r.y0) > 0.35 * min(g.height, r.height)) \
                    or (abs((g.y0 + g.y1) / 2 - (r.y0 + r.y1) / 2) < 4 and (r.x0 - g.x1 < 25 and g.x0 - r.x1 < 25)) \
                    or (vgap < 7 and x_overlap > 0.3 * min(g.width, r.width)):
                g.include_rect(r)
                placed = True
                break
        if not placed:
            groups.append(fitz.Rect(r))
    for r in groups:
        if r.width < 30 or r.height < 8 or area(r) < 250:
            continue
        if r.width > W * 0.9 and r.height > H * 0.3:
            continue
        if overlaps_any(r, [a["rect"] for a in assets], 0.5):
            continue
        assets.append({"rect": fitz.Rect(r.x0 - 1, r.y0 - 1, r.x1 + 1, r.y1 + 1),
                       "label": "公式（原版裁图）", "math": True})

    for a in assets:
        if not a.get("math"):
            r = a["rect"]
            changed = True
            while changed:
                changed = False
                for b in blocks:
                    br = b["rect"]
                    if br.height > 11 or br.height < 3:
                        continue
                    xo = min(r.x1, br.x1) - max(r.x0, br.x0)
                    if xo < 0.5 * min(r.width, br.width):
                        continue
                    text = b["text"]
                    if re.search(r"[.!?]$", text) or len(text.split()) > 12:
                        continue
                    if 0 <= r.y0 - br.y1 <= 4:
                        r.y0 = br.y0
                        changed = True
                    elif 0 <= br.y0 - r.y1 <= 4:
                        r.y1 = br.y1
                        changed = True
            a["rect"] = r
        r = a["rect"] & page.rect
        a["rect"] = r
        a["y"] = r.y0
        a["width"] = round(min(90, max(12, r.width / (page.rect.width * 0.5) * 80)), 1)
    return assets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("plan")
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args()

    doc = fitz.open(args.pdf)
    plan = json.load(open(args.plan, encoding="utf-8"))
    total = 0
    for i, (page, pg) in enumerate(zip(doc, plan["pages"])):
        if not pg["rows"]:
            continue
        assets = detect(page, pg)
        rows = pg["rows"]
        # drop pure formula rows that a crop replaces
        math_rects = [a["rect"] for a in assets if a.get("math")]
        keep = []
        for row in rows:
            r = fitz.Rect(row["bounds"])
            text = " ".join(p.get("source", "") for p in row["parts"])
            alpha = sum(c.isalpha() for c in text) / max(1, len(text))
            if row.get("kind") == "text" and alpha < 0.58 and len(text.split()) <= 28 and overlaps_any(r, math_rects, 0.6):
                continue
            keep.append(row)
        rows = keep

        inserted = []
        for a in assets:
            rect = a["rect"]
            pos = len(rows)
            mid = rect.y0 + rect.height * 0.5
            for j, row in enumerate(rows):
                if row["y"] >= mid:
                    pos = j
                    break
            y = rect.y0
            prev_y = rows[pos - 1]["y"] if pos > 0 else 0
            next_y = rows[pos]["y"] if pos < len(rows) else page.rect.height
            if y <= prev_y:
                y = prev_y + 0.01
            if y >= next_y:
                y = next_y - 0.01
            asset = {"kind": "asset", "label": a["label"], "y": round(y, 2),
                     "crop": [round(v, 2) for v in rect], "width": a["width"]}
            rows.insert(pos, asset)
            inserted.append(asset)
            total += 1
        pg["rows"] = rows
        if inserted:
            print(f"第 {i+1} 页：{len(inserted)} 个裁图")
    json.dump(plan, open(args.output, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"共插入 {total} 个裁图 -> {args.output}")


if __name__ == "__main__":
    main()
