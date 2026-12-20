# -*- coding: utf-8 -*-
"""tools/gate/gate_rc.py — 兼容转发：退出码语义唯一实现在 core/gate_rc.py（2026-12-20 下沉 core）。

旧路径 `from tools.gate import gate_rc`（全仓 10 处）不改；新代码请 `from core import gate_rc`。
"""
from core.gate_rc import (  # noqa: F401  兼容转发（旧路径）
    CRASH_MARKS,
    GATE_OK,
    GATE_REFUSED,
    GATE_VIOLATION,
    LEGAL,
    RC_FIXED,
    CheckUnavailable,
    classify,
    label,
    refuse,
    resolve,
    run_guarded,
)