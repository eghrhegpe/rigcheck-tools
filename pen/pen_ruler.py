# -*- coding: utf-8 -*-
"""pen/pen_ruler.py — 兼容转发：唯一实现已下沉 core/pen_ruler.py（2026-12-20，解 domain→pen 依赖）。

族内旧调用点仍可 `from pen.pen_ruler import ...`；新代码请直接 `from core import pen_ruler`。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.pen_ruler import (  # noqa: E402,F401
    DIRS, bone_of, thigh_plane, closed_arrays, closed, hit_depth, depth_fast,
)
