# -*- coding: utf-8 -*-
"""tools/animation/fastast.py — 兼容转发：唯一实现在 core/fastast.py（2026-12-20 下沉 core）。

toollint / docgen / unbound_scan 等共用；旧路径 `from tools.animation import fastast` 不改，
新代码请 `from core import fastast`。
"""
from core.fastast import (  # noqa: F401  兼容转发（旧路径）
    STATS,
    by_type,
    parse,
    uses_bpy,
    uses_bpy_top,
    walk,
)