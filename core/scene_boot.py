# -*- coding: utf-8 -*-
"""场景对象快速选择与 rest 快照：多个探针脚本共用的 main() 启动口径。"""
from __future__ import annotations


def pick_largest_armature():
    """骨数最多的 ARMATURE 对象。"""
    import bpy
    return max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda o: len(o.data.bones))


def pick_largest_skinned_mesh(arm=None):
    """顶点最多的带 Armature 修改器网格；给 arm 时要求修改器 object 指向 arm。"""
    import bpy
    if arm is None:
        objs = [o for o in bpy.data.objects if o.type == "MESH"
                and any(m.type == "ARMATURE" for m in o.modifiers)]
    else:
        objs = [o for o in bpy.data.objects if o.type == "MESH"
                and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    return max(objs, key=lambda o: len(o.data.vertices))


def rig_mesh_rest(rig, mesh):
    """返回 (rest_v float64 (N,3) 世界坐标, rest_m {骨名: 4x4 世界 rest 矩阵})。"""
    import numpy as np
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    return rest_v, rest_m
