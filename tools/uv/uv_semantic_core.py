# -*- coding: utf-8 -*-
"""tools/uv/uv_semantic_core.py — 兼容转发：唯一实现在 core/uv_semantic_core.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_semantic_core import (  # noqa: F401  兼容转发（旧路径）
    load_obj,
    load_obj_vt,
    load_obj_vn,
    load_obj_vtn,
    align_obj_normals,
    write_obj_vt,
    triangle_uv_jacobian,
    face_uv_dir,
    chart_metrics_raw,
    chart_metrics,
    flip_stats,
    flip_stats_obj,
    flip_stats_map,
    chart_align_angle,
    rotate_faces_uv,
    flip_breakdown,
)
