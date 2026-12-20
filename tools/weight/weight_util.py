# -*- coding: utf-8 -*-
"""tools/weight/weight_util.py — 兼容转发：纯读法在 core/weight_util.py；bpy 适配留本层。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)

from core.weight_util import (  # noqa: F401  兼容转发（旧路径）
    chain_weight,
    dominant,
    dominant_name,
    dominant_names,
    dominant_share,
    group_names,
)


def mesh_dom_scan(ob):
    """返回 (me, n, co, ed, names, dom)：rest 坐标、边索引与主导骨（bpy 适配留本层）。"""
    import numpy as np
    from riglib import rest_coords
    me = ob.data
    n = len(me.vertices)
    co = rest_coords(ob)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    names = group_names(ob)
    dom = dominant(names, me.vertices)
    return me, n, co, ed, names, dom
