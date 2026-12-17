# -*- coding: utf-8 -*-
"""目录剪枝扫描的共享原语：只走 dirent，跳过字节仓/子仓。"""
from __future__ import annotations

import os
from pathlib import Path


def walk_md_files(root, skip=(), prune=None):
    """收集 root 下所有 .md（跳过 .git 与 skip 中的目录名）。

    prune(d, entry, child) 返回真时跳过该子目录（供调用方叠加根级特例）。
    """
    out = []
    skip = set(skip or ())
    skip.add(".git")
    stack = [Path(root)]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    if e.name in skip:
                        continue
                    child = Path(e.path)
                    if prune is not None and prune(d, e, child):
                        continue
                    stack.append(child)
                elif e.name.endswith(".md"):
                    out.append(Path(e.path))
    return sorted(out)
