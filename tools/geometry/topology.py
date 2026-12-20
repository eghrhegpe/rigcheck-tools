# -*- coding: utf-8 -*-
"""tools/geometry/topology.py — 兼容转发：唯一实现已下沉 core/topology.py（2026-12-20，解 domain→tools 依赖）。

族内旧调用点仍可 `from tools.geometry.topology import ...`；新代码请直接 `from core import topology`。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.topology import (  # noqa: E402,F401
    SHELL_DEF, SHELL_DEFS, union_find, _poly_edges, face_groups, vertex_groups, groups,
)
