# -*- coding: utf-8 -*-
"""comment_prune.py — 把散落的注释压成"一节一句"，改的是文本，不是代码

为什么要有：查看器的注释是逐年累加的——日期、编号、实验数字、括号套括号的论证，
一段六七行，读者要找"这里为什么这样写"得先读一堆过程史。目标是把注释压到原来的
一成左右，每节留一句人话，少数硬约束单独留一条。

做法：只删/换注释，代码行一字不动。
  · 独立成块的 /* … */ 命中 `sections` 里的关键字 → 换成那一句
  · 其余独立注释行直接去掉
  · `guards` 里的 [代码片段, 一句话] 在对应代码行上方插一条
  · `// eslint-disable` / `@ts-` 这类指令永远保留

用法：
    python _rigcheck/comment_prune.py defect_viewer/app.js --spec /tmp/spec.json --dry
    python _rigcheck/comment_prune.py defect_viewer/app.js --spec /tmp/spec.json --write
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio   # Windows 控制台打印 →/× 会抛，统一兜底

KEEP_DIRECTIVE = re.compile(r"^\s*//\s*(eslint|@ts-|prettier|@type|#region|sourceMappingURL)")
# 行尾注释里出现这些 = 过程史（日期/编号/docs/期号），按"文本预算"删掉
INLINE_HISTORY = re.compile(
    r"docs/\d|R\d+-F|\b(19|20)\d\d-\d\d(-\d\d)?\b"      # 文档号 / 修订号 / 日期
    r"|\b\d{2}-\d{2}\b|^\s*//\s*\d{2,4}[:：]"               # 12-06：这类期号前缀
    r"|（\d{2,4}[）:：]|（1\d{2}|（7\d{2}")                     # 括号里的期号


def comment_col(line: str):
    """返回这一行真正的 // 注释起点（跳过字符串里的 //）；没有就 -1。"""
    q = None
    esc = False
    i = 0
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


def _replace_header(lines: list, header: str):
    """把文件开头的说明块换成一句；没有开头块就插一句。"""
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].lstrip().startswith(("/*", "//", "<!--")):
        j = i
        if lines[i].lstrip().startswith("/*"):
            while j < len(lines) and "*/" not in lines[j]:
                j += 1
        elif lines[i].lstrip().startswith("<!--"):
            while j < len(lines) and "-->" not in lines[j]:
                j += 1
        return lines[:i] + [f"/* {header} */"] + lines[j + 1:]
    return lines[:i] + [f"/* {header} */", ""] + lines[i:]


def prune_text(text: str, sections: dict, guards: list, strip_inline=True, header=""):
    lines = text.split("\n")
    if header:
        lines = _replace_header(lines, header)
    out, dropped = [], 0
    i = 0
    hits = set()
    while i < len(lines):
        s = lines[i].strip()
        # 多行块注释
        if s.startswith("/*") and "*/" not in s:
            j = i
            while j < len(lines) and "*/" not in lines[j]:
                j += 1
            block = "\n".join(lines[i:j + 1])
            repl = _match(block, sections, hits)
            if repl:
                out.append(f"/* {repl} */")
            else:
                dropped += 1
            i = j + 1
            continue
        if s.startswith("<!--"):
            j = i
            while j < len(lines) and "-->" not in lines[j]:
                j += 1
            block = "\n".join(lines[i:j + 1])
            repl = _match(block, sections, hits)
            if repl:
                out.append(f"<!-- {repl} -->")
            else:
                dropped += 1
            i = j + 1
            continue
        if s.startswith("/*") and s.endswith("*/"):
            if header and s == f"/* {header} */":   # 文件头那句原样留住，不当普通块删
                out.append(s)
                i += 1
                continue
            repl = _match(s, sections, hits)
            if repl:
                out.append(f"/* {repl} */")
            else:
                dropped += 1
            i += 1
            continue
        if s.startswith("//"):
            if KEEP_DIRECTIVE.match(lines[i]):
                out.append(lines[i])
            else:
                dropped += 1
            i += 1
            continue
        col = comment_col(lines[i]) if strip_inline else -1
        if col > 0 and INLINE_HISTORY.search(lines[i][col:]):
            out.append(lines[i][:col].rstrip())
        else:
            out.append(lines[i])
        i += 1

    # guards：插在锚点代码行上方（锚点必须唯一命中，否则报出来）
    for code, note in guards:
        idx = [k for k, ln in enumerate(out) if code in ln]
        if not idx:
            print(f"  ! 守卫锚点没找到：{code[:50]}", file=sys.stderr)
            continue
        k = idx[0]
        if out[k].strip().startswith("//"):
            continue
        out.insert(k, f"// {note}")
    return "\n".join(out), dropped, hits


def _match(block: str, sections: dict, hits: set):
    for key, line in sections.items():
        if key in block:
            hits.add(key)
            return line
    return None


def main(argv=None):
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--spec", required=True, help="JSON：{sections:{关键字:一句}, guards:[[代码,一句],…]}")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--keep-inline", action="store_true", help="保留带编号/日期的行尾注释")
    a = ap.parse_args(argv)
    p = Path(a.path)
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    before = p.read_text(encoding="utf-8")
    after, dropped, hits = prune_text(before, spec.get("sections") or {}, spec.get("guards") or [],
                                      strip_inline=not a.keep_inline,
                                      header=spec.get("header") or "")
    miss = set(spec.get("sections") or {}) - hits
    def _count(t):
        return (len(re.findall(r"/\*.*?\*/", t, re.S))
                + len(re.findall(r"^\s*//.*$", t, re.M)))
    cb, ca = _count(before), _count(after)
    print(f"{p.name}: 注释块 {cb} → {ca}（{ca / max(cb,1):.0%}） · 删块 {dropped} · 样式节未命中 {sorted(miss) if miss else '无'}")
    if a.write:
        p.write_text(after, encoding="utf-8")
        print(f"  已写入 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
