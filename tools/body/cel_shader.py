# -*- coding: utf-8 -*-
"""tools/body/cel_shader.py — 兼容转发：唯一实现已下沉 core/cel_shader.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import cel_shader`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.cel_shader import (  # noqa: E402,F401
    _STEP_FACTORS, _STEP_POS, _srgb_base, _norm_base, _steps, _ramp, _mix, _separate,
    _hair_layer, build_material, apply,
)
