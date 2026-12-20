# -*- coding: utf-8 -*-
"""tools/geometry/facing.py — 兼容转发：唯一实现已下沉 core/facing.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import facing`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.facing import (  # noqa: E402,F401
    HERE, TOE_PATS, FOOT_PATS, SHIN_PATS, AXIS_LABEL, _find_bone, front_frame, detect_facing,
    FRONT_AXES, FRONT_FALLBACK, parse_front_axis, resolve_front, front_cam_offset,
    front_ortho_width, analyze_scene, _find_blender, main,
)

if __name__ == "__main__":
    from core.facing import main as _rc_main
    _rc_sys.exit(_rc_main(_rc_sys.argv[1:]))
