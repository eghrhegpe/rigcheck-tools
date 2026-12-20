# -*- coding: utf-8 -*-
"""infrastructure/reports/reportlib.py — 兼容转发：唯一实现在 core/reportlib.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.reportlib import (  # noqa: F401  兼容转发（旧路径）
    LAYERS,
    STDOUT_LIMIT,
    code,
    emit,
    REASON,
    verdict_code,
)
