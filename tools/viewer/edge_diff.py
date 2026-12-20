# -*- coding: utf-8 -*-
"""tools/viewer/edge_diff.py — 兼容转发：唯一实现已下沉 core/edge_diff.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import edge_diff`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.edge_diff import (  # noqa: E402,F401
    FLOOR_PX, floor_for, band_fg, row_edges, _centroid_from_rows, longest_run,
    compare_arrays, compare_masks, _compare_core, aggregate_views, compare_dirs, selfcheck,
    main,
)

if __name__ == "__main__":
    from core.edge_diff import main as _rc_main
    _rc_sys.exit(_rc_main())
