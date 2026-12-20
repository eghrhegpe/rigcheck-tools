# -*- coding: utf-8 -*-
"""tools/uv/uv_probe.py — 兼容转发：唯一实现在 core/uv_probe.py（2026-12-20 下沉 core，解 domain→uv 依赖）。

落点：`core/uv_probe.py`（本文件只做 re-export，新代码请直接 `from core import uv_probe`）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.uv_probe import (  # noqa: E402,F401
    UV_PROBE_REV, _islands, _loop_uv, _tri_areas_3d, _tri_areas_uv,
    main, raster_overlap, uv_key,
)
