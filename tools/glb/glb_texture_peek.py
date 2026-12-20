# -*- coding: utf-8 -*-
"""tools/glb/glb_texture_peek.py — 兼容转发：唯一实现在 core/glb_texture_peek.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.glb_texture_peek import (  # noqa: F401  兼容转发（旧路径）
    pot_dimensions,
    pot_summary,
    image_size,
    REV,
    PBR_SLOTS,
    load_glb,
    _slot_at,
    _slot_image,
    probe_texture,
    _verdict,
    print_texture_summary,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "glb_texture_peek.py"), run_name="__main__")
