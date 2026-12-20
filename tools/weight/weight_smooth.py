# -*- coding: utf-8 -*-
"""tools/weight/weight_smooth.py — 兼容转发：唯一实现在 core/weight_smooth.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.weight_smooth import (  # noqa: F401  兼容转发（旧路径）
    SMOOTH_REV,
    adjacency,
    rigid_map,
    grade_factor,
    smooth,
    max_gradient,
    read_weights,
    write_weights,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "weight_smooth.py"), run_name="__main__")
