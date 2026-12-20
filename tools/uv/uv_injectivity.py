# -*- coding: utf-8 -*-
"""tools/uv/uv_injectivity.py — 兼容转发：唯一实现在 core/uv_injectivity.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_injectivity import (  # noqa: F401  兼容转发（旧路径）
    missing_uv_corners,
    require_uv_corners,
    _tri_area2,
    triangle_faces,
    chart_groups_from_corners,
    _sat_separated,
    tri_positive_overlap,
    _aabb,
    _sat_axes,
    DEFAULT_MAX_OVERLAP_PAIRS,
    _prefetch_overlap_data,
    _build_overlap_grid,
    _grid_candidates,
    _grid_insert_row,
    _scan_overlap_rows,
    find_overlaps,
    face_orientation_parity,
    audit_faces,
    exact_legal,
    pick_legal_candidate,
)
