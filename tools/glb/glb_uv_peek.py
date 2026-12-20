# -*- coding: utf-8 -*-
"""tools/glb/glb_uv_peek.py — 兼容转发：唯一实现在 core/glb_uv_peek.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.glb_uv_peek import (  # noqa: F401  兼容转发（旧路径）
    png_dimensions,
    pot_dimensions,
    pot_summary,
    lazy_union_find,
    write_json,
    REV,
    load_glb,
    SOF_MARKERS,
    image_size,
    acc,
    _rel_to_root,
    write_png,
    draw_uvmap,
    grade,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "glb_uv_peek.py"), run_name="__main__")
