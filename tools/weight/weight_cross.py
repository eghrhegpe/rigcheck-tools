# -*- coding: utf-8 -*-
"""tools/weight/weight_cross.py — 兼容转发：唯一实现在 core/weight_cross.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.weight_cross import (  # noqa: F401  兼容转发（旧路径）
    write_json,
    _FAM_W_MIN,
    _STEP_P95_MAX,
    classify,
    geo_dijkstra,
    is_finger,
    judgeable,
    same_chain,
    verdict,
    _co,
    main,
)
from core.geom import seg_dist  # noqa: F401  兼容旧测试源码约束

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "weight_cross.py"), run_name="__main__")
