# -*- coding: utf-8 -*-
"""tools/rig/rig_profile.py — 兼容转发：唯一实现在 core/rig_profile.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.rig_profile import (  # noqa: F401  兼容转发（旧路径）
    ACCEPT_EDGE_COUNT,
    ACCEPT_NEAR_MARGIN,
    ACCEPT_SLIP_MM,
    ACCEPT_STRETCH_CLOTH,
    ACCEPT_STRETCH_HAIR,
    ACCEPT_STRETCH_SKIN,
    ACCEPT_SUM_UNDER,
    ACCEPT_XTALK_MM,
    GEOM_HEAD_GAP,
    GEOM_HEAD_GAP_BAND,
    GEOM_SPAN_LONG,
    GEOM_SPAN_SECOND,
    GEOM_TOP_HIGH,
    HAIR_ROOT_ANCHOR,
    HAIR_SEGMENTS,
    PARAMS,
    RIG_PROFILE_REV,
    SHOT_GATE_RES,
    SHOT_ORTHO_MARGIN,
    SHOT_RES,
    TEX_MAX,
    WEIGHT_CUTOFF,
    WEIGHT_MAX_INFLUENCES,
    WEIGHT_OFFZONE_LIFT,
    WEIGHT_SMOOTH_ITERS,
    main,
    table,
)


if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "rig_profile.py"),
                   run_name="__main__")
