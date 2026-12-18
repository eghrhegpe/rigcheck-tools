"""core/mesh_scan.py — 权重体检常用的网格/边/主导骨扫描。"""
from __future__ import annotations


def mesh_edges(me):
    """Blender Mesh 的边索引表：返回 (M,2) int64 ndarray（共享读取，避免各脚本手抄边表推导式）。"""
    import numpy as np
    ed = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ed)
    return ed.reshape(-1, 2)


def mesh_dom_scan(ob):
    """返回 (me, n, co, ed, names, dom)：rest 坐标、边索引与主导骨。"""
    import numpy as np
    from riglib import rest_coords
    from weight.weight_util import dominant, group_names
    me = ob.data
    n = len(me.vertices)
    co = rest_coords(ob)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    names = group_names(ob)
    dom = dominant(names, me.vertices)
    return me, n, co, ed, names, dom
