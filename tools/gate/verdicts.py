# -*- coding: utf-8 -*-
"""tools/gate/verdicts.py — 兼容转发：判词归一化唯一实现在 core/verdicts.py（2026-12-20 下沉 core）。

旧路径 `from tools.gate.verdicts import normalize` 不改；新代码请 `from core.verdicts import normalize`。
"""
from core.verdicts import (  # noqa: F401  兼容转发（旧路径）
    CLASSES,
    EXIT,
    EXPLICIT,
    PREFIX,
    SUFFIX,
    aggregate,
    exit_code,
    normalize,
)