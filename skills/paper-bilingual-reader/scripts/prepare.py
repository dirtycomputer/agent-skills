#!/usr/bin/env python3
"""Extract translatable blocks and sentence boundaries from a born-digital PDF.

Fallback when MinerU is unavailable. It reads the PDF text layer with PyMuPDF,
keeps the original page images for the left column, and writes:

  blocks.json  page/row/sentence structure with explicit highlight rectangles
  meta.json    page count, word count, reflow pages, table of contents
  input.tsv    one sentence per line, with context comments, for translation

Usage:
  python3 prepare.py paper.pdf workdir [--scope body|all] [--two-col auto|yes|no]

Options:
  --scope body   translate up to the references/appendix (default)
  --scope all    also emit references and appendix
  --two-col auto detect two-column pages (default); yes/no force the setting
"""
import argparse
import json
import os
import re
import sys
import unicodedata

import fitz

ABBREV = [
    "e.g", "i.e", "et al", "Fig", "Figs", "Eq", "Eqs", "Sec", "Secs", "Tab",
    "No", "vs", "cf", "approx", "resp", "Dr", "Mr", "Ms", "Prof", "al", "etc",
    "Inc", "Ltd", "St", "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep",
    "Sept", "Oct", "Nov", "Dec", "Proc", "Conf", "Vol", "pp", "p", "ch", "Thm",
    "Lem", "Def", "Assum", "App", "Cor", "w.r.t", "i.i.d", "min", "max", "s.t",
]
ABBREV_RE = re.compile(
    r"(?:\b(?:" + "|".join(re.escape(a) for a in ABBREV) + r")\.|\b[A-Z]\.)$"
)
MATH_RE = re.compile(r"[=∼≈∑∈≥≤→←∂∇≜]")


def normalized(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text).casefold() if ch.isalnum())


def block_glyphs(raw_block, matrix):
    glyphs = []
    line_no = 0
    for line in raw_block.get("lines", []):
        for span in line["spans"]:
            for char in span.get("chars", []):
                glyphs.append((char["c"], fitz.Rect(char["bbox"]) * matrix, line_no))
        line_no += 1
    return glyphs


def locate_sentences(glyphs, sentences):
    """Return per-sentence line rectangles, matching in reading order.

    Using explicit rectangles avoids the reader's "unique match" requirement,
    which fails on repeated phrases such as "Contributions." in one paragraph.
    """
    keys, offsets = [], []
    for n, (char, _, _) in enumerate(glyphs):
        key = normalized(char)
        keys.append(key)
        offsets.extend([n] * len(key))
    stream = "".join(keys)
    cursor = 0
    result = []
    for sentence in sentences:
        key = normalized(sentence)
        if not key:
            result.append(None)
            continue
        start = stream.find(key, cursor)
        if start < 0:
            result.append(None)
            continue
        end = start + len(key)
        first, last = offsets[start], offsets[end - 1] + 1
        lines = {}
        for char, box, line_no in glyphs[first:last]:
            if char.isspace():
                continue
            rect = fitz.Rect(box)
            if rect.is_empty:
                continue
            if line_no in lines:
                lines[line_no].include_rect(rect)
            else:
                lines[line_no] = rect
        rects = []
        for rect in lines.values():
            inset = min(rect.height * 0.12, 1.4)
            rect.y0 += inset
            rect.y1 -= inset
            rects.append([round(v, 2) for v in rect])
        result.append(rects or None)
        cursor = end
    return result


def clean_text(text):
    text = text.replace("­", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for a, b in [("ﬀ", "ff"), ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬃ", "ffi"), ("ﬄ", "ffl")]:
        text = text.replace(a, b)
    return text


def split_sentences(text):
    pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“‘(\[])", text)
    merged = []
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if merged and ABBREV_RE.search(merged[-1]):
            merged[-1] = merged[-1] + " " + piece
        else:
            merged.append(piece)
    out = []
    for s in merged:
        if not any(ch.isalnum() for ch in s):
            if out:
                out[-1] += " " + s
        else:
            out.append(s)
    return out


def block_info(raw_block):
    parts = []
    sizes, fonts = [], []
    bold = False
    last_char = ""
    for line in raw_block.get("lines", []):
        prev = None
        line_text = []
        for span in line["spans"]:
            size = span.get("size", 10)
            sizes.append(size)
            fonts.append(span.get("font", ""))
            if span.get("flags", 0) & 16 or "Bold" in span.get("font", "") or "bold" in span.get("font", ""):
                bold = True
            chars = span.get("chars")
            if not chars:
                txt = span.get("text", "")
                if txt:
                    if line_text and not line_text[-1].endswith(" ") and not txt.startswith(" "):
                        line_text.append(" ")
                    line_text.append(txt)
                    prev = span.get("bbox")
                continue
            for ch in chars:
                c = ch["c"]
                box = ch["bbox"]
                if c.isspace():
                    if line_text and not line_text[-1].endswith(" "):
                        line_text.append(" ")
                    prev = box
                    continue
                if prev is not None and line_text and c.isalnum() and not line_text[-1].endswith(" "):
                    gap = box[0] - prev[2]
                    if gap > max(1.0, size * 0.12):
                        line_text.append(" ")
                line_text.append(c)
                prev = box
        joined = "".join(line_text).strip()
        if last_char == "-" and joined[:1].islower():
            if parts and parts[-1] == " ":
                parts.pop()
            parts.append(joined)
        else:
            parts.append(joined)
        parts.append(" ")
        last_char = joined[-1:] if joined else ""
    return clean_text("".join(parts)), sizes, fonts, bold


def is_noise(text, bbox, page_no, page_height):
    _, y0, _, y1 = bbox
    if not text:
        return True
    if page_no > 1 and y1 < 62:
        return True
    if y0 > page_height - 55:
        return True
    stripped = text.strip()
    if re.fullmatch(r"[\divxlcIVXLC\-–—\s]+", stripped):
        return True
    if re.fullmatch(r"\d+", stripped):
        return True
    if re.match(r"^(arxiv|arXiv):", stripped) and len(stripped) < 90:
        return True
    if re.match(r"^(Published as a conference paper at|Preprint\.?$|Under review)", stripped, re.I):
        return True
    return False


def classify(text, sizes, fonts, bold):
    low = text.lower().strip()
    if re.match(r"^(figure|fig\.|table|algorithm|listing)\s*\d+\s*[:.]", low):
        return "caption"
    if any(("Mono" in f or "Courier" in f or "Code" in f or "Inconsolata" in f) for f in fonts):
        return "code"
    if re.search(r"[←→]\s|\breturn\b|\bdef \b|\bfor \(|\bwhile \(", text) and len(text) < 500:
        return "code"
    max_size = max(sizes) if sizes else 0
    if re.fullmatch(r"(abstract|introduction|related work|background|method|methods|approach|experiments?|results?|discussion|conclusion|limitations?|references|bibliography|appendix)", low):
        return "heading"
    if re.match(r"^\d+(\.\d+)+\.?\s+[A-Z]", text) and len(text) < 140 and bold:
        return "heading"
    if re.match(r"^\d+(\.\d+)*\.?\s+[A-Z]", text) and len(text) < 140 and max_size >= 10.5 and (bold or max_size >= 11.4):
        return "heading"
    if len(text) < 80 and (max_size >= 11.6 or (bold and max_size >= 10.8)):
        return "heading"
    return "text"


def detect_two_col(infos, width):
    prose = [x for x in infos if x[6] == "text" and len(x[1]) > 80 and 8.0 <= max(x[2] or [0]) <= 12.5]
    left = [x for x in prose if x[5][2] < width * 0.55]
    right = [x for x in prose if x[5][0] > width * 0.45]
    return len(left) >= 2 and len(right) >= 1 and len(prose) >= 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("outdir")
    ap.add_argument("--scope", choices=["body", "all"], default="body")
    ap.add_argument("--two-col", choices=["auto", "yes", "no"], default="auto")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    doc = fitz.open(args.pdf)
    pages, blocks_out = [], []
    refs_started = False
    reflow_pages = []
    for page in doc:
        page_no = page.number + 1
        width, height = page.rect.width, page.rect.height
        rd_flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
        raw_blocks = [b for b in page.get_text("rawdict", flags=rd_flags)["blocks"] if b.get("type") == 0]
        infos = []
        for block in raw_blocks:
            text, sizes, fonts, bold = block_info(block)
            bbox = [round(v, 2) for v in block["bbox"]]
            max_size = max(sizes) if sizes else 0
            if is_noise(text, bbox, page_no, height) or len(text) < 4:
                continue
            if max_size < 8.4 and not re.match(r"^(figure|table|algorithm)", text, re.I):
                continue
            kind = classify(text, sizes, fonts, bold)
            infos.append((block, text, sizes, fonts, bold, bbox, kind))

        if args.two_col == "yes":
            two_col = True
        elif args.two_col == "no":
            two_col = False
        else:
            two_col = detect_two_col(infos, width)

        title_key = None
        if page_no == 1 and infos:
            top = max(infos, key=lambda x: max(x[2] or [0]))
            title_key = tuple(top[5])
        abstract_y = None
        for i, (block, text, sizes, fonts, bold, bbox, kind) in enumerate(infos):
            if tuple(bbox) == title_key:
                infos[i] = (block, text, sizes, fonts, bold, bbox, "heading")
            if kind == "heading" and re.match(r"^abstract\b", text, re.I):
                abstract_y = bbox[1]

        rows, bidx = [], 0
        for block, text, sizes, fonts, bold, bbox, kind in infos:
            if page_no == 1 and abstract_y is not None and bbox[1] < abstract_y and tuple(bbox) != title_key:
                continue
            if page_no == 1 and tuple(bbox) != title_key and len(text.split()) < 18 and re.search(
                r"(university|institute|laborator|innovation center|correspondence|equal contribution|co-first|@|†|‡)", text, re.I):
                continue
            bidx += 1
            bid = f"p{page_no}-b{bidx}"
            if re.fullmatch(r"(references|bibliography)", text.strip(), re.I):
                refs_started = True
            elif re.match(r"^(references|bibliography)\b", text, re.I) and len(re.findall(r"\b(19|20)\d{2}\b", text)) >= 2:
                refs_started = True
            if refs_started and args.scope == "body":
                continue
            if kind == "heading" and re.match(r"^(appendix|appendices)\b", text.strip(), re.I) and args.scope == "body":
                refs_started = True
                continue
            if kind == "code":
                continue
            letters = re.findall(r"[A-Za-z]{2,}", text)
            if kind == "heading" and len(letters) < 3 and re.search(r"[≜∑∈≤≥→←∂∇αβγλμσ]", text):
                continue
            sentences = [text] if kind in ("heading", "caption") else split_sentences(text)
            if not sentences:
                continue
            words = text.split()
            if kind == "text" and len(words) < 5 and not re.search(r"[.?!]$", text):
                continue
            numeric = sum(1 for w in words if re.fullmatch(r"[\d.,%$+\-–—]+", w))
            if kind == "text" and words and numeric / len(words) > 0.42:
                continue
            if kind == "text" and text.count("%") >= 3 and len(words) < 120:
                continue
            if kind == "text" and len(words) <= 9 and not re.search(r"[.?!:]$", text) and sum(1 for w in words if w[:1].isupper()) >= len(words) * 0.6:
                continue
            if kind == "text" and len(words) <= 12 and not re.search(r"[a-z]{3}", text):
                continue
            alpha_ratio = sum(c.isalpha() for c in text) / max(1, len(text))
            if kind == "text" and len(words) <= 8 and alpha_ratio < 0.55 and MATH_RE.search(text):
                continue
            glyphs = block_glyphs(block, page.rotation_matrix)
            rects = locate_sentences(glyphs, sentences)
            if any(r is None for r in rects):
                print(f"警告：{bid} 有句子无法定位", file=sys.stderr)
            row = {
                "id": bid,
                "kind": kind if kind in ("heading", "caption") else "text",
                "y": bbox[1],
                "bounds": bbox,
                "sentences": [{"id": f"{bid}-s{j+1}", "en": s, "rects": rects[j]} for j, s in enumerate(sentences)],
                "text": text,
            }
            rows.append(row)
            blocks_out.append({"page": page_no, "id": bid, "kind": row["kind"], "sentences": [s["en"] for s in row["sentences"]]})

        ys = [r["y"] for r in rows]
        reflow = two_col or any(b < a - 0.5 for a, b in zip(ys, ys[1:]))
        if reflow:
            reflow_pages.append(page_no)
        pages.append({"page": page_no, "rows": rows, "two_col": reflow})

    norm = lambda s: "".join(ch for ch in unicodedata.normalize("NFKD", s).casefold() if ch.isalnum())
    toc_entries = []
    for lvl, title, pno in doc.get_toc() or []:
        if lvl > 2:
            continue
        target = None
        for pg in pages:
            if pg["page"] != pno:
                continue
            for row in pg["rows"]:
                if row["kind"] == "heading" and norm(row["text"]).startswith(norm(title)[:24]):
                    target = row["id"]
                    break
            if target:
                break
        if target:
            toc_entries.append({"label": title, "target": target})

    cleaned, seen_labels = [], set()
    for item in toc_entries:
        label = item["label"].strip()
        if sum(ch.isdigit() for ch in label) >= 2 or re.match(r"^(method|model|average)\b", label, re.I):
            continue
        if label.casefold() in seen_labels:
            continue
        seen_labels.add(label.casefold())
        cleaned.append(item)
    toc_entries = cleaned
    if not toc_entries:
        for pg in pages:
            for row in pg["rows"]:
                if row["kind"] == "heading" and len(row["text"]) < 90:
                    toc_entries.append({"label": row["text"], "target": row["id"]})
            if len(toc_entries) >= 18:
                break

    prev_last = None
    for pg in pages:
        for row in pg["rows"]:
            first = row["sentences"][0]["en"] if row["sentences"] else ""
            if prev_last and first[:1].islower():
                row["context"] = prev_last
            if row["sentences"]:
                prev_last = row["sentences"][-1]["en"]

    meta = {
        "pages": len(doc),
        "words": sum(len(s.split()) for b in blocks_out for s in b["sentences"]),
        "blocks": len(blocks_out),
        "two_col_pages": reflow_pages,
        "scope": args.scope,
        "toc": toc_entries,
    }
    with open(os.path.join(args.outdir, "blocks.json"), "w", encoding="utf-8") as f:
        json.dump({"pages": pages}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.outdir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.outdir, "input.tsv"), "w", encoding="utf-8") as f:
        for pg in pages:
            for row in pg["rows"]:
                f.write(f"# block {row['id']} kind={row['kind']} page={pg['page']} | {row['text'][:90]}\n")
                if row.get("context"):
                    f.write(f"# context: {row['context'][:240]}\n")
                for s in row["sentences"]:
                    f.write(f"{s['id']}\t{s['en']}\n")
    print(json.dumps({k: v for k, v in meta.items() if k != "toc"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
