# -*- coding: utf-8 -*-
"""infrastructure/registry/limits.py — 兼容转发：唯一实现在 core/limits.py。"""
from core.limits import (  # noqa: F401  兼容转发（旧路径）
    DIR,
    crit,
    limit,
    over,
    param,
    rule,
    state,
    tol,
)
