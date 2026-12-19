# -*- coding: utf-8 -*-
"""claim_scope.py — 技能卡「绝对化断言」体检。

为什么要有这一件（2026-12-06）：
    技能卡写了一句「拆分件不展 UV / 网页版不支持 X」，模型读到就会当成普适规则去拒绝用户，
    而那句实测其实只覆盖一种输入形态。手册本身不会拦人，只能靠这条 lint 把「没有适用条件、
    没有证据」的绝对化断言揪出来。

判据（故意只盯"拒绝型"措辞，避免噪声）：
    一行里出现 ABSOLUTE 里的词 → 要求它附近（同段 ±WINDOW 行）同时出现
    SCOPE（适用/不适用/判据/形态…）与 EVIDENCE（实测/证据/docs//截图…），否则记一条 issue。

用法：
    python claim_scope.py <file.md> [...]      # 退出码 1 = 有未标注适用条件的断言
"""
from pathlib import Path
import argparse
import os
import re
import sys

ABSOLUTE = ["不展 UV", "跳过 UV", "不走本卡", "不支持", "不可用", "入口灰"]
SCOPE = ["适用", "不适用", "判据", "前置条件", "当且仅当", "形态", "情形"]
EVIDENCE = ["实测", "证据", "docs/", "截图", "复现"]
WINDOW = 25
STYLE_BAN = ["不许", "不得", "禁止", "严禁", "别按"]


def check_text(text, path="<text>"):
    lines = text.splitlines()
    issues = []
    for i, line in enumerate(lines):
        hit = [t for t in ABSOLUTE if t in line]
        if not hit:
            continue
        lo, hi = max(0, i - WINDOW), min(len(lines), i + WINDOW + 1)
        ctx = "\n".join(lines[lo:hi])
        missing = []
        if not any(k in ctx for k in SCOPE):
            missing.append("适用条件")
        if not any(k in ctx for k in EVIDENCE):
            missing.append("证据")
        if missing:
            issues.append({"file": path, "line": i + 1, "term": hit[0],
                           "missing": missing, "text": line.strip()[:80]})
    return issues


def style_issues(text, path="<text>"):
    """正向提示词体检：技能卡用「做什么」表述，少用禁令式措辞。"""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        hit = [t for t in STYLE_BAN if t in line]
        if hit:
            out.append({"file": path, "line": i, "term": hit[0], "text": line.strip()[:80]})
    return out


def check_file(path):
    with open(path, encoding="utf-8") as f:
        return check_text(f.read(), path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--style", action="store_true", help="额外检查禁令式措辞")
    a = ap.parse_args(argv)
    files = []
    for p in a.paths:
        if os.path.isdir(p):
            for root, _dirs, names in os.walk(p):
                files += [os.path.join(root, n) for n in names if n.endswith(".md")]
        else:
            files.append(p)
    issues = []
    for f in files:
        issues += check_file(f)
        if a.style:
            for it in style_issues(Path(f).read_text(encoding="utf-8"), f):
                print(f"STYLE {it['file']}:{it['line']} [{it['term']}] {it['text']}")
    for it in issues:
        print(f"{it['file']}:{it['line']} [{it['term']}] 缺{'/'.join(it['missing'])} → {it['text']}")
    if not a.quiet:
        print(f"CLAIMS files={len(files)} issues={len(issues)}")
    return 1 if issues else 0


if __name__ == "__main__":
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()   # 打印 ✓⚠→ 在 GBK 控制台/管道会抛 UnicodeEncodeError（docs/143 修复 #6）
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main, sys.argv[1:]))
