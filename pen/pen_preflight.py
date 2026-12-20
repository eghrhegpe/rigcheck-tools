# -*- coding: utf-8 -*-
"""pen/pen_preflight.py — 兼容转发：唯一实现已下沉 core/pen_preflight.py（2026-12-20，解 domain→pen 依赖）。

新代码请直接 `from core import pen_preflight`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.abspath(__file__))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.pen_preflight import (  # noqa: E402,F401
    SKILL, GATES, WELD, mesh_arrays, check, main,
)

if __name__ == "__main__":
    import runpy as _rc_rp
    _rc_rp.run_module("core.pen_preflight", run_name="__main__")
