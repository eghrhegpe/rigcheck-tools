# -*- coding: utf-8 -*-
"""统一 diff 文本的行号解析：`toollint._diff_py` / `docs_lint._added_linenos` 共用。"""
from __future__ import annotations


def added_line_numbers(diff_text):
    """从 `git diff -U0` 文本提取新文件里 `+` 行号集合（`-` 行不推进新行号）。"""
    out, ln = set(), None
    for line in (diff_text or "").splitlines():
        if line.startswith("@@"):
            try:
                ln = int(line.split("+")[1].split("@@")[0].strip().split(",")[0])
            except (IndexError, ValueError):
                ln = None
            continue
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            if ln is not None:
                out.add(ln)
                ln += 1
        elif line.startswith("-"):
            continue          # -U0 下删除行不推进新文件行号
        elif ln is not None:
            ln += 1
    return out
