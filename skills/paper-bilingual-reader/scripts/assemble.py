#!/usr/bin/env python3
"""Combine extracted blocks with a Chinese TSV and emit a reader plan.

Usage: python3 assemble.py blocks.json meta.json zh.tsv -o plan.json \
          --title "中文标题" --book-meta "版本信息" --url "https://arxiv.org/abs/..."
zh.tsv rows: sentence_id<TAB>中文译文
"""
import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blocks")
    ap.add_argument("meta")
    ap.add_argument("zh")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--book-meta", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--dummy", action="store_true")
    args = ap.parse_args()

    blocks = json.load(open(args.blocks, encoding="utf-8"))["pages"]
    meta = json.load(open(args.meta, encoding="utf-8"))

    translations = {}
    if not args.dummy:
        with open(args.zh, encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.rstrip("\n")
                if not line.strip() or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) < 2:
                    sys.exit(f"{args.zh}:{lineno}: 需要 sentence_id<TAB>译文")
                zh = "\t".join(parts[1:]).strip()
                if not zh:
                    sys.exit(f"{args.zh}:{lineno}: 译文为空")
                translations[parts[0].strip()] = zh

    out_pages = []
    expected = 0
    for pg in blocks:
        rows = []
        for row in pg["rows"]:
            parts = []
            for s in row["sentences"]:
                if args.dummy:
                    zh = "【译】" + s["en"]
                else:
                    zh = translations.get(s["id"], "")
                    if not zh:
                        sys.exit(f"缺少译文：{s['id']}（{s['en'][:60]}）")
                expected += 1
                part = {"id": s["id"], "source": s["en"], "zh": zh}
                if s.get("rects"):
                    part["rects"] = s["rects"]
                parts.append(part)
            rows.append({
                "id": row["id"],
                "kind": row["kind"],
                "y": round(row["y"], 2),
                "bounds": row["bounds"],
                "parts": parts,
            })
        out_pages.append({"align_rows": not pg.get("two_col", False), "rows": rows})

    plan = {
        "title": args.title,
        "meta": args.book_meta,
        "source_url": args.url,
        "source_lang": "en",
        "target_lang": "zh-CN",
        "pages": out_pages,
        "toc": meta.get("toc", []),
    }
    json.dump(plan, open(args.output, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(out_pages)} pages, {expected} sentence pairs -> {args.output}")


if __name__ == "__main__":
    main()
