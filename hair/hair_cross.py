# -*- coding: utf-8 -*-
"""hair/hair_cross.py — 兼容转发：唯一实现已下沉 core/hair_cross.py（2026-12-20，解 domain→hair 依赖）。

族内旧调用点仍可 `from hair.hair_cross import ...`；新代码请直接 `from core import hair_cross`。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
import bpy  # noqa: F401  保留「本文件碰 bpy」的台账声明（runner=blender_file）
from core.hair_cross import (  # noqa: E402,F401
    ONSURF_MM, _groups, _mine, world_verts, penetration, penetration_multi, _probe, _arg,
    _pose, main,
)
