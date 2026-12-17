# -*- coding: utf-8 -*-
"""文档语料范围单一实现：doc_scale（体量预算）与 term_lint（术语 lint）共用。"""
from __future__ import annotations

from pathlib import Path

CORPUS_GLOBS = (("docs", "*.md"), (".agents/skills", "**/*.md"))
EXTRA_FILES = ("AGENTS.md", "ACTIVE.md", "README.md")


def corpus_files(root, skip_docs_readme=False):
    """返回排序后的文档路径列表；跳过 docs/_archive/ 下的归档证据。"""
    root = Path(root)
    files = set()
    for sub, pat in CORPUS_GLOBS:
        base = root / sub
        if not base.is_dir():
            continue
        for p in base.glob(pat):
            if sub == "docs":
                if skip_docs_readme and p.name == "README.md":
                    continue
                if "_archive" in p.parts:
                    continue
            files.add(p)
    for name in EXTRA_FILES:
        p = root / name
        if p.is_file():
            files.add(p)
    return sorted(files)
