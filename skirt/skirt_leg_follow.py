"""skirt_leg_follow.py — 给裙面加「部分跟随大腿」的权重（撞不过就跟着走）

    blender -b --factory-startup -P skirt_leg_follow.py -- <in.blend> <out.blend> [DIST=0.025] [W=0.5]

为什么需要：VRM 弹簧只有 8 链 × 3 节 + 球/胶囊碰撞体，45° 能靠碰撞体把穿透压到 9mm，
但 60°/90° 的残点落在链间隙与髋褶，加粗半径只会把布整体推离（u2-spring-shells.md 实测）。
撞不过就换个思路：让贴着腿的那圈裙面**部分跟腿走**，相对运动一降，穿透自然掉。

做法：对裙带每个顶点，量它到最近腿面的距离；距离 < DIST 的按 (1 - d/DIST) * W 的比例
把权重挪给同侧 `L_Thigh` / `R_Thigh`，原有裙骨权重按 (1 - 挪走量) 缩放后归一。
只动裙带（part_7 全部 + part_4 的 z ≤ 腰口段），腰以上与外侧不碰。
"""
from __future__ import annotations

import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from tools.gate.units_contract import waist_z  # noqa: E402

a = sys.argv[sys.argv.index("--") + 1:]
src, dst = a[0], a[1]
DIST = float(a[2]) if len(a) > 2 else 0.025
W = float(a[3]) if len(a) > 3 else 0.5

bpy.ops.wm.open_mainfile(filepath=src)

ob7 = bpy.data.objects["tripo_part_7"]
ob4 = bpy.data.objects["tripo_part_4"]
wz = waist_z()


def leg_tree(name):
    ob = bpy.data.objects[name]
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    mw = ob.matrix_world
    V = [mw @ v.co for v in me.vertices]
    F = [[i for i in p.vertices] for p in me.polygons]
    bpy.data.meshes.remove(me)
    return BVHTree.FromPolygons(V, F, all_triangles=False)


trees = {"L_Thigh": leg_tree("tripo_part_2"), "R_Thigh": leg_tree("tripo_part_1")}
stats = {}
for ob in (ob7, ob4):
    band = [i for i, v in enumerate(ob.data.vertices)
            if ob.name != "tripo_part_7" or True]
    if ob is ob4:
        band = [i for i, v in enumerate(ob.data.vertices) if (ob.matrix_world @ v.co).z <= wz]
    gi = {g.name: g.index for g in ob.vertex_groups}
    for bone in ("L_Thigh", "R_Thigh"):
        if bone not in gi:
            gi[bone] = ob.vertex_groups.new(name=bone).index
    touched = 0
    for i in band:
        p = ob.matrix_world @ ob.data.vertices[i].co
        best = (1e9, None)
        for bone, tree in trees.items():
            loc, _n, _i, d = tree.find_nearest(p)
            if loc is not None and d < best[0]:
                best = (d, bone)
        d, bone = best
        if bone is None or d >= DIST:
            continue
        add = (1.0 - d / DIST) * W
        if add <= 1e-4:
            continue
        v = ob.data.vertices[i]
        cur = [(g.group, g.weight) for g in v.groups]
        total = sum(w for _g, w in cur) or 1.0
        for g, w in cur:
            ob.vertex_groups[g].add([i], w / total * (1.0 - add), "REPLACE")
        ob.vertex_groups[gi[bone]].add([i], add, "REPLACE")
        touched += 1
    stats[ob.name] = touched

print("FOLLOW %s dist=%.3f W=%.2f touched=%s" % (dst, DIST, W, stats))
bpy.ops.wm.save_as_mainfile(filepath=dst)
