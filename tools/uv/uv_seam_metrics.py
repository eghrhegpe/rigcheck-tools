# -*- coding: utf-8 -*-
"""tools/uv/uv_seam_metrics.py — 兼容转发：唯一实现在 core/uv_seam_metrics.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.uv_seam_metrics import (  # noqa: F401  兼容转发（旧路径）
    up,
    _obj_io,
    _geom,
    classify_parts,
    load_obj,
    face_areas3,
    face_areas2,
    build_edges,
    chart_id,
    dihedral_deg,
    visible_faces,
    face_normals,
    weld_by_position,
    measure,
    xatlas_uv,
    layout_png,
    matched_faces,
    compare_regions,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "uv_seam_metrics.py"), run_name="__main__")
