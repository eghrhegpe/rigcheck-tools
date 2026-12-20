# -*- coding: utf-8 -*-
"""comment_audit.py — 查看器注释体量体检（给人看的"文本预算"）

为什么要有：查看器的注释越写越长，一段动辄 6 行，里面塞日期、编号、实验数字、
括号套括号的论证。读者要的是"这段为什么存在"，不是"当时怎么试出来的"。
但"该砍多少"不能凭感觉——先量：每个文件有多少注释行/字符、平均多长、
多少条引用了 docs 编号或 R 系列编号（跨仓会漂移）、多少条超过 100 字。

用法：
    python _rigcheck/comment_audit.py            # 摘要表
    python _rigcheck/comment_audit.py --json     # 逐文件明细（给脚本/测试用）
    python _rigcheck/comment_audit.py --list-long  # 点名最长的 20 条
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import json
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
VIEWER = HERE / "defect_viewer"

# 术语密度：这些词在注释里出现，读者要先学一套内部黑话才看得懂
JARGON = ("判据", "口径", "台账", "闸门", "读数", "出库", "落库", "走查",
          "红线", "白模", "形变", "借还", "代次", "单源", "真源", "冷启")
# 编号引用：跨仓会漂移，读者也查不到
REF = re.compile(r"docs/\d{3,4}|R\d+-F\d+|\bF\d{1,3}\b|ADR-0\d+|\bdocs/\d+/\d+")

JS_BLOCK = re.compile(r"/\*.*?\*/", re.S)
JSDOC_TAG = re.compile(r"^\s*\*?\s*@\w+.*$", re.M)
JS_LINE = re.compile(r"^\s*//.*$", re.M)
HTML = re.compile(r"<!--.*?-->", re.S)


def comment_col(line: str):
    """行内 // 注释的真实起点（跳过字符串里的 //，如 URL）；没有则 -1。"""
    q, esc, i = None, False, 0
    while i < len(line) - 1:
        c = line[i]
        if q:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == q:
                q = None
        else:
            if c in "\"'`":
                q = c
            elif c == "/" and line[i + 1] == "/":
                return i
        i += 1
    return -1


# 私有旧名保留给既有调用方
_comment_col = comment_col


def comments_of(path: Path):
    """拆出注释片段（不含代码）。整行 //、独立 /* */、以及行尾 // 都算。"""
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    if path.suffix == ".html":
        out = HTML.findall(text)
    elif path.suffix in (".js", ".mjs"):
        out = JS_BLOCK.findall(text) + JS_LINE.findall(text)
        for ln in text.split("\n"):
            col = comment_col(ln)
            if col > 0:
                out.append(ln[col:])
    elif path.suffix == ".css":
        out = JS_BLOCK.findall(text)
    return text, out


def prose_of(block: str) -> str:
    """单块预算只量「散文」：JSDoc 的 @param/@returns 是类型签名，不是给人读的论证。
    整块长度会把一个带 3 个参数的标注算成 140 字长句，逼人删类型（2026-12-07 实测）。"""
    b = block.replace("/*", "").replace("*/", "")   # 先剥定界符，单行 `/** @type {...} */` 才认得出是标签
    b = JSDOC_TAG.sub("", b)
    b = re.sub(r"^\s*\*\s?", "", b, flags=re.M)
    return re.sub(r"\s+", "", b)


def audit_one(path: Path):
    text, blocks = comments_of(path)
    chars = sum(len(b) for b in blocks)
    # 注释"行数"：块注释按内部换行数算，行注释算 1
    lines = sum(b.count("\n") + 1 if b.lstrip().startswith("/*") else 1 for b in blocks)
    total_lines = text.count("\n") + 1
    code_chars = len(re.sub(r"\s", "", text)) - len(re.sub(r"\s", "", "".join(blocks)))
    long_ones = [b.strip() for b in blocks if len(prose_of(b)) > 100]
    return {
        "file": str(path.relative_to(VIEWER)),
        "lines": total_lines,
        "comment_lines": lines,
        "comment_chars": chars,
        "chars_per_comment": round(chars / lines, 1) if lines else 0,
        "comment_share": round(chars / max(code_chars + chars, 1), 3),
        "refs": sum(1 for b in blocks if REF.search(b)),
        "jargon": sum(1 for b in blocks if any(w in b for w in JARGON)),
        "long": len(long_ones),
        "_long": long_ones,
    }


def targets(root: Path):
    files = [root / "app.js", root / "index.html", root / "viewer.css"]
    files += sorted((root / "js").glob("*.js"))
    return [f for f in files if f.is_file()]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(VIEWER))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list-long", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root)
    rows = [audit_one(p) for p in targets(root)]
    rows.sort(key=lambda r: -r["comment_chars"])
    tot = {k: sum(r[k] for r in rows) for k in ("lines", "comment_lines", "comment_chars", "refs", "jargon", "long")}
    tot["chars_per_comment"] = round(tot["comment_chars"] / max(tot["comment_lines"], 1), 1)
    if a.json:
        print(json.dumps({"files": rows, "total": tot}, ensure_ascii=False, indent=1))
        return 0
    print(f"{'文件':28s} {'行':>5s} {'注释行':>6s} {'注释字':>7s} {'均长':>5s} {'占比':>5s} {'编号':>4s} {'黑话':>4s} {'超长':>4s}")
    for r in rows[:18]:
        print(f"{r['file']:28s} {r['lines']:5d} {r['comment_lines']:6d} {r['comment_chars']:7d} "
              f"{r['chars_per_comment']:5.1f} {r['comment_share']*100:4.0f}% {r['refs']:4d} {r['jargon']:4d} {r['long']:4d}")
    print(f"{'合计':28s} {tot['lines']:5d} {tot['comment_lines']:6d} {tot['comment_chars']:7d} "
          f"{tot['chars_per_comment']:5.1f} {'':5s} {tot['refs']:4d} {tot['jargon']:4d} {tot['long']:4d}")
    if a.list_long:
        allc = []
        for r in rows:
            for c in r["_long"]:
                allc.append((len(c), r["file"], " ".join(c.split())[:110]))
        for n, f, c in sorted(allc, reverse=True)[:20]:
            print(f"\n[{n:4d}字] {f}: {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
