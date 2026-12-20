# -*- coding: utf-8 -*-
"""diagnostics/probes/response_core.py — 兼容转发：唯一实现在 core/response_core.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.response_core import (  # noqa: F401  兼容转发（旧路径）
    REGION,
    ARM_LIKE,
    anchors_by_vote,
    anchors,
    region_of,
    owner_off,
    rigid,
    class_hint,
    arc_mm,
    response_r,
)
from core.geom import seg_dist  # noqa: F401  re-export for tests monkeypatch
