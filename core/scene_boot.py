# -*- coding: utf-8 -*-
"""场景对象快速选择与 rest 快照：多个探针脚本共用的 main() 启动口径。"""
from __future__ import annotations

import os

_NO_DEFAULT = object()


def blend_exists(path):
    """参数文件存在性守卫：不存在打印统一 SKIP 文案并返回 False。"""
    if not os.path.exists(path):
        print("SKIP 文件不存在")
        return False
    return True


def pick_largest_armature(default=_NO_DEFAULT):
    """骨数最多的 ARMATURE 对象（空表默认抛 ValueError；传 `default=` 才返回缺省）。"""
    import bpy
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if default is _NO_DEFAULT:
        return max(arms, key=lambda o: len(o.data.bones))
    return max(arms, key=lambda o: len(o.data.bones), default=default)


def pick_largest_skinned_mesh(arm=None, default=_NO_DEFAULT):
    """顶点最多的带 Armature 修改器网格；给 arm 时要求修改器 object 指向 arm。"""
    import bpy
    if arm is None:
        objs = [o for o in bpy.data.objects if o.type == "MESH"
                and any(m.type == "ARMATURE" for m in o.modifiers)]
    else:
        objs = [o for o in bpy.data.objects if o.type == "MESH"
                and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if default is _NO_DEFAULT:
        return max(objs, key=lambda o: len(o.data.vertices))
    return max(objs, key=lambda o: len(o.data.vertices), default=default)


def rig_meshes(arm, include_parent=False):
    """属于 arm 的 MESH 列表；include_parent 时把 parent==arm 的件也算入。"""
    import bpy
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers):
            out.append(o)
        elif include_parent and getattr(o, "parent", None) == arm:
            out.append(o)
    return out


def open_rig_mesh(path, include_parent=False):
    """打开 blend 并选出骨数最多的 ARMATURE 与它名下顶点最多的蒙皮网格。"""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = pick_largest_armature()
    if include_parent:
        mesh = max(rig_meshes(rig, include_parent=True), key=lambda o: len(o.data.vertices))
    else:
        mesh = pick_largest_skinned_mesh(rig)
    return rig, mesh


def rig_mesh_rest(rig, mesh):
    """返回 (rest_v float64 (N,3) 世界坐标, rest_m {骨名: 4x4 世界 rest 矩阵})。"""
    import numpy as np
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    return rest_v, rest_m



def show_all_objects():
    """取消全场景对象的隐藏状态（视口/隐藏标记）。"""
    import bpy
    for o in bpy.data.objects:
        o.hide_set(False)
        o.hide_viewport = False


def open_rig_scene(path, include_parent=True, unhide=False):
    """打开 blend，返回骨数最多 ARMATURE 与其名下网格列表（可选取消隐藏全场景）。"""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=path)
    arm = pick_largest_armature()
    ms = rig_meshes(arm, include_parent=include_parent)
    if unhide:
        show_all_objects()
    return arm, ms



def pick_largest_pair():
    """骨数最多 ARMATURE + 顶点最多带 Armature 修改器网格（旧脚本启动口径，按任意 Armature 修改器判定）。"""
    return pick_largest_armature(), pick_largest_skinned_mesh()


def open_rig_pair(path):
    """打开 blend 并返回 (pick_largest_pair 骨架, 网格)。"""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=path)
    return pick_largest_pair()
