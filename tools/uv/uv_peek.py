# -*- coding: utf-8 -*-
"""tools/tools/uv/uv_peek.py — 兼容转发：唯一实现在 core/uv_peek.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.uv_peek import (  # noqa: F401  兼容转发（旧路径）
    UV_TOOL_REV,
    UV_SEMANTIC_REVS,
    uv_semantic_gap,
    _uv_face_loops,
    uv_topo_face_labels,
    uv_topo_island_labels,
    uv_island_labels,
    uv_island_count,
    overlap_component_count,
    weld_shell_count,
    parse_uv,
    main,
    _write_json,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "uv_peek.py"), run_name="__main__")
