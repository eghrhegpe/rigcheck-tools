# -*- coding: utf-8 -*-
"""tools/uv/uv_part_regions.py — 兼容转发：唯一实现在 core/uv_part_regions.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.uv_part_regions import (  # noqa: F401  兼容转发（旧路径）
    components,
    regions,
    hair_regions,
    detail_regions,
    classify_parts,
)
