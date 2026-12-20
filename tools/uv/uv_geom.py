# -*- coding: utf-8 -*-
"""uv/uv_geom.py — 兼容转发：唯一实现在 core/uv_geom.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_geom import (  # noqa: F401  兼容转发（旧路径）
    tri_area2,
    signed_area2,
    abs_area2,
    polygon_signed_area,
    face_areas3,
    weld_faces_by_position,
    uv_chart_labels,
)
