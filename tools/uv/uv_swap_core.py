# -*- coding: utf-8 -*-
"""tools/uv/uv_swap_core.py — 兼容转发：唯一实现在 core/uv_swap_core.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_swap_core import (  # noqa: F401  兼容转发（旧路径）
    read_obj,
    to_obj_space,
    face_key,
    build_index,
    checker_image,
    chart_ids_of_faces,
    _grow,
    _nearest_other,
    border_distance,
    _rasterize_uv_tri,
    _bilinear_uv,
    _barycentric_sample,
    bake_by_faces,
    seam_gap,
    _bary3,
    feather_across_seams,
    _sample,
    seam_step,
    gutter_taps,
    tangent_frame_from_tri,
    bake_tangent_normal_by_faces,
)
