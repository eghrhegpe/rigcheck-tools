# -*- coding: utf-8 -*-
"""tools/part/part_peek.py — 兼容转发：唯一实现在 core/part_peek.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.part_peek import (  # noqa: F401  兼容转发（旧路径）
    TOOL_REV,
    _METRICS,
    _COLS,
    _HEAD,
    _CHANGE_TEXT,
    SEMANTIC_REVS,
    changed_metrics,
    semantic_gap,
    load_obj,
    load_glb_mesh,
    _FBX_HINT,
    load_mesh,
    _bowtie_verts,
    severity_of,
    severity_tag_of,
    analyze,
    band_label,
    _cell,
    print_report,
    print_compare,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "part_peek.py"), run_name="__main__")
