# -*- coding: utf-8 -*-
"""uv/uv_obj_io.py — 兼容转发：唯一实现在 core/uv_obj_io.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_obj_io import (  # noqa: F401  兼容转发（旧路径）
    _tri_raw,
    _poly_raw,
    contract_tri_corners,
    contract_tri_1based,
    contract_tri_arrays,
    contract_poly_corners,
    contract_poly_arrays,
    contract_uv_corners,
    contract_vt_polygons,
)
