# -*- coding: utf-8 -*-
"""mesh/mesh_penetration_util.py — 兼容转发：唯一实现在 core/mesh_penetration_util.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.mesh_penetration_util import (  # noqa: F401  兼容转发（旧路径）
    SKIN_PREFIX_HAIR,
    _cur,
    _dominant,
    _tris,
    _world,
    build_kdtree,
    build_links,
    cells,
    group_name_map,
    hair_parts,
    ps,
    rest_state,
    verdict,
)