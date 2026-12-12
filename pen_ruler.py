"""pen_ruler.py — 裙穿透的唯一尺子（裙侧口径）

为什么单独一个模块：同一条判据在 render_matrix / skirt_verdict / skirt_clearance_probe 里
各写过一遍，改一处漏两处；这里只留一份，谁要量穿透就调它。

语义（ADR-009 二十.237/二十.241 钉死的那套）
  · 裙顶点是否落在腿件**体内**：三个方向各打一条穿透射线，数命中次数的奇偶，多数投票判定。
  · 深度 = 到腿面的最近距离。
  · 腿件先沿大腿骨轴切掉骨盆桩（z 到 0.616 那段）再补洞：裙腰天然埋在骨盆桩里，
    不切就恒报穿模——这是"怎么抓都修不好"的固定底噪来源。

坐标：BVH 与查询点统一在**世界系**。旧版 render_matrix 用局部系搭 BVH、拿世界系骨平面去切，
在非单位变换的资产上会静默错位（本资产 matrix_world 恰为单位阵，所以一直没露）。

骨名走别名（Rigify DEF-thigh.L / Tripo L_Thigh 都认）。
"""
from __future__ import annotations

import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

DIRS = [Vector((1, 0, 0)), Vector((0.37, 0.93, 0.11)), Vector((-0.62, 0.28, 0.73))]


def bone_of(arm, *names):
    for n in names:
        if n in arm.pose.bones:
            return n
    return None


def thigh_plane(name, arm):
    """该腿件对应的大腿骨（世界）head 与指向膝盖的单位向量；用于切掉骨盆桩。"""
    if name.endswith("1"):
        bn = bone_of(arm, "DEF-thigh.L", "L_Thigh")
    elif name.endswith("2"):
        bn = bone_of(arm, "DEF-thigh.R", "R_Thigh")
    else:
        bn = bone_of(arm, "DEF-thigh.L", "L_Thigh", "DEF-thigh.R", "R_Thigh")
    if bn is None:
        raise RuntimeError("pen_ruler: 找不到大腿骨，无法切骨盆桩（资产骨名不在别名表里）")
    pb = arm.pose.bones[bn]
    h = arm.matrix_world @ pb.head
    d = ((arm.matrix_world @ pb.tail) - h).normalized()
    return h, d


def closed_arrays(ob, arm=None):
    """同 closed()，但返回 (V, F) 数组，供离线重建 BVH（模拟与测量解耦）。

    F 在整条动画上不变（只有顶点动），所以每帧只存 V 即可。
    """
    import bpy
    if arm is None:
        arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.transform(ob.matrix_world)          # 先搬进世界系，后面与骨平面同一坐标系
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=5e-5)
    h, d = thigh_plane(ob.name, arm)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co - h).dot(d) < 0], context="VERTS")
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    # 法线朝外统一：补洞面方向不定，depth_fast 靠它判内外，必须先理一遍
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.faces.ensure_lookup_table()
    V = [v.co.copy() for v in bm.verts]
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    bpy.data.meshes.remove(me)
    return V, F


def closed(ob, arm=None):
    """把腿件变成世界系闭合体 BVH：焊重顶点 → 切掉髋以上 → 补洞。"""
    V, F = closed_arrays(ob, arm)
    return BVHTree.FromPolygons(V, F, all_triangles=False)


def hit_depth(trees, p):
    """点 p（世界系）落在腿体内则返回穿深（米），否则 0。"""
    votes = 0
    for dv in DIRS:
        d = dv.normalized()
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for t in trees:
                h = t.ray_cast(o + d * cur, d, 60.0 - cur)
                if h[0] is not None and (best is None or h[3] < best[3]):
                    best = h
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < len(DIRS) / 2.0:
        return 0.0
    dep = None
    for t in trees:
        h = t.find_nearest(Vector(p))
        if h[3] is not None:
            dep = h[3] if dep is None else min(dep, h[3])   # 最近的面，不是最远的腿
    return dep or 0.0


def depth_fast(trees, p):
    """同口径的快速版：单个最近面 + 法线符号判内外（要求闭合且法线朝外）。

    与 hit_depth 的差别：hit_depth 每点最多 3 方向 × 48 步射线；本函数每点每腿 1 次
    find_nearest。代价是依赖法线朝向——法线反了的件会整片判错，所以必须先用
    hit_depth 抽样校准（probe 的 PEN_VALIDATE=1）。
    """
    best = None
    pv = Vector(p)
    for t in trees:
        h = t.find_nearest(pv)
        if h[3] is None:
            continue
        co, nor, _, dist = h
        if (pv - co).dot(Vector(nor)) < 0.0 and (best is None or dist < best):
            best = dist
    return best or 0.0
