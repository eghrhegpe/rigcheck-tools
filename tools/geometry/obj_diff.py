# -*- coding: utf-8 -*-
"""tools/geometry/obj_diff.py — 兼容转发：唯一实现已下沉 core/obj_diff.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import obj_diff`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.obj_diff import (  # noqa: E402,F401
    DIFF_TOOL_REV, diff, diff_json, pair_mode, METRIC_REV, CHANGED_KEYS, mark_stale,
    usable_worse,
)
