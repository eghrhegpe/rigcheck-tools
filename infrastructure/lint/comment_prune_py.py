# -*- coding: utf-8 -*-
"""comment_prune_py.py — Python 文件的注释预算：docstring 只留第一句，过程史删掉

和 comment_prune.py 同一套思路，换成 Python 的两种注释载体：
  · docstring（模块/函数/类）：只保留第一句（≤60 字），其余删
  · 整行 `#`：删掉；但分节线 `# ---- 缓存 ----`、编码声明、`# noqa/type/fmt/pragma` 保留
  · 行尾 `#`：带日期/编号的删，其余留

只动注释，不动代码。用法：
    python _rigcheck/comment_prune_py.py _rigcheck/viewer_serve.py --module-doc "一句话" [--write]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import exit_cli  # noqa: E402
import argparse
import ast
import re
import sys
from pathlib import Path

KEEP_HASH = re.compile(
    r"^\s*#\s*(-\*-|noqa|type:|fmt:|pragma|!\[|PYTEST|coverage)"
    r"|^\s*#\s*[-=─—]{3,}"
)
HISTORY = re.compile(
    r"docs/\d|R\d+-F|ADR-0\d|\b(19|20)\d\d-\d\d(-\d\d)?\b|\b(1[0-9]{2}|7[0-9]{2})[/：:]"
)


def first_sentence(text: str, limit: int = 60) -> str:
    s = " ".join(text.strip().splitlines()[0].split())
    if len(s) <= limit:
        return s
    for sep in ("。", "；", "；", "：", "，", ","):
        i = s.find(sep)
        if 8 < i <= limit:
            return s[:i]
    return s[:limit].rstrip() + "…"


def rewrite(path: Path, module_doc: str = "", write=False):
    src = path.read_text(encoding="utf-8")
    lines = src.split("\n")
    tree = ast.parse(src)
    edits = []          # (start0, end0, new_lines)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            continue
        start, end = first.lineno - 1, (first.end_lineno or first.lineno) - 1
        indent = " " * (first.col_offset)
        text = first.value.value
        if isinstance(node, ast.Module):
            if not module_doc:
                continue
            new = module_doc
        else:
            new = first_sentence(text)
        edits.append((start, end, [f'{indent}"""{new}"""']))

    out, i, delta_note = [], 0, 0
    edits.sort()
    by_start = {s: (e, new) for s, e, new in edits}
    while i < len(lines):
        if i in by_start:
            end, new = by_start[i]
            out.extend(new)
            i = end + 1
            continue
        ln = lines[i]
        s = ln.strip()
        if s.startswith("#"):
            if KEEP_HASH.match(ln):
                out.append(ln)
            else:
                delta_note += 1
            i += 1
            continue
        # 行尾注释
        col = ln.find("#")
        if col > 0 and HISTORY.search(ln[col:]):
            out.append(ln[:col].rstrip())
            i += 1
            continue
        out.append(ln)
        i += 1
    new_src = "\n".join(out)
    ast.parse(new_src)          # 改完必须还能解析
    if write:
        path.write_text(new_src, encoding="utf-8")
    return src, new_src, delta_note


def main(argv=None):
    import rigcheck_util
    rigcheck_util.ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--module-doc", default="", help="模块 docstring 压成这一句")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    p = Path(a.path)
    before, after, dropped = rewrite(p, a.module_doc, write=a.write)
    print(f"{p.name}: {len(before)} → {len(after)} 字符 · 删掉整行注释 {dropped} 条")
    if a.write:
        print("  已写入", p)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
