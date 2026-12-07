#!/usr/bin/env python3
"""Structural QA for generated bilingual reader HTML files."""
import glob
import json
import os
import re
import sys

CJK = re.compile(r"[㐀-鿿]")


def main():
    files = sys.argv[1:] or sorted(glob.glob("output/*.html"))
    for path in files:
        if os.path.basename(path) == "index.html":
            continue
        raw = open(path, encoding="utf-8").read()
        m = re.search(r'<script id="article" type="application/json">(.*?)</script>', raw, re.S)
        if not m:
            print(f"{path}: 未找到数据块")
            continue
        data = json.loads(m.group(1).replace("<", "\\u003c"))
        pages = data["pages"]
        parts = [p for pg in pages for row in pg["rows"] for p in row.get("parts", [])]
        zh = [p["zh"] for p in parts]
        empty = sum(1 for z in zh if not z.strip())
        ascii_only = sum(1 for z in zh if len(CJK.findall(z)) < 2 and len(z) > 10)
        bad_rects = 0
        for pg in pages:
            for group in pg["over"]:
                for r in group["r"]:
                    if not (0 <= r[0] < r[2] <= pg["width"] + 0.5 and 0 <= r[1] < r[3] <= pg["height"] + 0.5):
                        bad_rects += 1
        toc_ids = {row["id"] for pg in pages for row in pg["rows"] if "id" in row}
        bad_toc = [t for t in data["toc"] if t["target"] not in toc_ids]
        assets = sum(1 for pg in pages for row in pg["rows"] if row.get("kind") == "asset")
        size = os.path.getsize(path) / 1024 / 1024
        print(f"{os.path.basename(path)}: {len(pages)} 页, {len(parts)} 句, 空译 {empty}, 英文残留 {ascii_only}, "
              f"越界热区 {bad_rects}, 裁图 {assets}, 目录失配 {len(bad_toc)}, {size:.1f} MB, title={data['title'][:40]}")


if __name__ == "__main__":
    main()
