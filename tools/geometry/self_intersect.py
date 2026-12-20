# -*- coding: utf-8 -*-
"""tools/geometry/self_intersect.py — 兼容转发：唯一实现在 core/self_intersect.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.self_intersect import (  # noqa: F401  兼容转发（旧路径）
    CELL_FACTOR,
    MAX_CANDIDATES,
    DEFAULT_EPS_REL,
    BARY_INSIDE,
    DEGENERATE_RATIO,
    SHALLOW_DEPTH_REL,
    _tri_fan,
    triangulate,
    _seg_tri_hit,
    _cross_norm,
    _bary_min,
    _in_tri,
    _penetration_components,
    _penetration_depth,
    _evidence_length,
    _pair_kind,
    _proj2d,
    _tri2d_overlap,
    _poly_area2d,
    _clip2d_overlap_area,
    _as_xyz,
    _degenerate_mask,
    _degen_reason,
    validate_finding,
    summarize_depth,
    _broad_limit_result,
    check_mesh,
    check_parts,
    _cross_pair_test,
    load,
    check_file,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "self_intersect.py"), run_name="__main__")
