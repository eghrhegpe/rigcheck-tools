# -*- coding: utf-8 -*-
"""BVH 的单一口径（需要 bpy / bmesh，只能在 Blender 里跑）。

与 `core.skirt_bvh.bvh_tris` 的分工：
· 本模块的 `closed_bvh(ob)` —— 从**网格对象**出发，先焊合 0.05mm 内的重复点、
  再填洞，得到一个「闭合壳」的 BVH。用于回答「这个壳围住了什么」（碰撞/内外判定）。
· `core.skirt_bvh.bvh_tris(vs, idx)` —— 从**已有面集**出发，把多边形炸成独立三角形
  再建树，顶点不复用。用于回答「两组面集是否相交」。

两者的差别不是风格：前者会改拓扑（焊+填洞），后者不动索引、只重建树。
混用会让「穿模对数」和「内外判定」互相污染，所以故意放在两个模块里。

口径来源：原本 cloth_bake / cloth_bake_cluster / cloth_bake_ssd 三份逐字相同的
`closed_bvh`（dist=5e-5、sides=0、all_triangles=False 三个参数都是调过的）。
"""
import bmesh
from mathutils.bvhtree import BVHTree

WELD_DIST = 5e-5   # 焊合距离（米）：0.05mm，比 0.1mm 焊接口径更保守
HOLE_SIDES = 0     # 0 = 不限边数，任意长度的洞都填


def closed_bvh(ob):
    """网格对象 → 焊合 + 填洞后的 BVH（`all_triangles=False`，保留原多边形）。"""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=WELD_DIST)
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=HOLE_SIDES)
    bm.faces.ensure_lookup_table()
    V = [v.co.copy() for v in bm.verts]
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return BVHTree.FromPolygons(V, F, all_triangles=False)


# ── 射线投票内外判定（cloth_bake_cluster / cloth_bake_ssd / pen_ruler 共用）──
RAY_DIRS = ((1.0, 0.0, 0.0), (0.37, 0.93, 0.11), (-0.62, 0.28, 0.73))
RAY_STEPS = 48
RAY_COVER = 60.0
RAY_EPS = 1e-5


def ray_inside(trees, p, dirs=RAY_DIRS):
    """多方向射线穿透次数奇偶多数投票，判定点 p（世界系）是否在闭合壳体内。"""
    from mathutils import Vector
    votes = 0
    pts = Vector(p)
    for dv in dirs:
        d = Vector(dv).normalized()
        o, n, cur = pts, 0, 0.0
        for _ in range(RAY_STEPS):
            best = None
            for b in trees:
                h = b.ray_cast(o + d * cur, d, RAY_COVER - cur)
                if h[0] is not None and (best is None or h[3] < best[3]):
                    best = h
            if best is None:
                break
            n += 1
            cur += best[3] + RAY_EPS
        votes += (n % 2)
    return votes >= len(dirs) / 2.0


def inside_depth(trees, p, dirs=RAY_DIRS, combine="max"):
    """点在壳内时返回到壳面的深度（combine='max' 取最深腿，'min' 取最近面），否返 0。"""
    if not ray_inside(trees, p, dirs):
        return 0.0
    from mathutils import Vector
    pv = Vector(p)
    dep = None
    for b in trees:
        h = b.find_nearest(pv)
        if h[3] is not None:
            dep = h[3] if dep is None else (max(dep, h[3]) if combine == "max" else min(dep, h[3]))
    return dep or 0.0
