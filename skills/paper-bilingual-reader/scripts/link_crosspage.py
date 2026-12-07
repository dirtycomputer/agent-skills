#!/usr/bin/env python3
"""Give both visible fragments of a page-spanning sentence the same highlight id.

Usage: python3 link_crosspage.py plan.json -o plan-linked.json
"""
import json
import sys

END = ".!?。！？"


def row_text(row):
    return " ".join(p.get("source", "") for p in row.get("parts", [])).strip()


def main():
    src = sys.argv[1]
    out = sys.argv[sys.argv.index("-o") + 1]
    plan = json.load(open(src, encoding="utf-8"))
    pages = plan["pages"]
    linked = 0
    for i in range(1, len(pages)):
        prev_rows, cur_rows = pages[i - 1]["rows"], pages[i]["rows"]
        if not prev_rows or not cur_rows:
            continue
        prev, cur = prev_rows[-1], cur_rows[0]
        if prev.get("kind") != "text" or cur.get("kind") != "text":
            continue
        prev_text, cur_text = row_text(prev), row_text(cur)
        if not prev_text or not cur_text:
            continue
        if not cur_text[:1].islower() or prev_text.rstrip().endswith(tuple(END)):
            continue
        prev_parts, cur_parts = prev.get("parts", []), cur.get("parts", [])
        if not prev_parts or not cur_parts:
            continue
        if prev_parts[-1]["zh"].rstrip().endswith(tuple(END)):
            continue
        cur_parts[0]["id"] = prev_parts[-1]["id"]
        linked += 1
        print(f"第 {i}->{i+1} 页：{prev_parts[-1]['id']} ← {cur_text[:55]!r}")
    json.dump(plan, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"链接 {linked} 处跨页句 -> {out}")


if __name__ == "__main__":
    main()
