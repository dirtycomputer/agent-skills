#!/usr/bin/env python3
"""Validate a translation TSV against the sentence input.

Usage: python3 check_translation.py input.tsv zh.tsv
"""
import re
import sys

CJK = re.compile(r"[㐀-鿿]")


def read_input(path):
    out = []
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line or line.startswith("#"):
            continue
        sid, en = line.split("\t", 1)
        out.append((sid, en))
    return out


def main():
    inp, out = sys.argv[1], sys.argv[2]
    expected = read_input(inp)
    got = {}
    duplicates = []
    for lineno, line in enumerate(open(out, encoding="utf-8"), 1):
        line = line.rstrip("\n")
        if not line.strip() or line.startswith("#"):
            continue
        if "\t" not in line:
            print(f"第 {lineno} 行缺少制表符")
            continue
        sid, zh = line.split("\t", 1)
        if sid in got:
            duplicates.append(sid)
        got[sid] = zh.strip()

    missing = [sid for sid, _ in expected if not got.get(sid)]
    extra = [sid for sid in got if sid not in {s for s, _ in expected}]
    problems = []
    for sid, en in expected:
        zh = got.get(sid, "")
        if not zh:
            continue
        cjk = len(CJK.findall(zh))
        if cjk < 2 and len(en.split()) > 3:
            problems.append((sid, "中文过少", zh[:60]))
        elif cjk / max(1, len(zh)) < 0.25 and len(en.split()) > 6:
            problems.append((sid, "中文占比低", zh[:60]))
        if zh.strip() == en.strip() and len(en.split()) > 2:
            problems.append((sid, "未翻译", zh[:60]))
        ratio = len(zh) / max(1, len(en.split()))
        if ratio < 0.35 or ratio > 4.5:
            problems.append((sid, f"长度比例异常 {ratio:.1f}", zh[:60]))

    print(f"句子 {len(expected)}，译文 {len(got)}，缺失 {len(missing)}，多余 {len(extra)}，重复 {len(duplicates)}，可疑 {len(problems)}")
    for sid in missing[:20]:
        print("缺失", sid)
    for sid in extra[:10]:
        print("多余", sid)
    for sid, kind, sample in problems[:30]:
        print("可疑", sid, kind, "|", sample)
    if missing or extra or duplicates or problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
