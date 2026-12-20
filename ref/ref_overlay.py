# -*- coding: utf-8 -*-
"""ref/ref_overlay.py — 兼容转发：唯一实现在 core/ref_overlay.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.ref_overlay import (  # noqa: F401  兼容转发（旧路径）
    HERE,
    FILL,
    DBG,
    _largest_component_bbox,
    _grow_into_near_bg,
    _largest_component_mask,
    _mask_floodfill,
    _mask_bgmodel,
    ref_mask,
    refine_mask,
    bbox_of,
    iou,
    band_ious,
    width_profile,
    torso_band,
    band_center,
    squeeze_mask,
    _mtime,
    _tool_version,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "ref_overlay.py"), run_name="__main__")
