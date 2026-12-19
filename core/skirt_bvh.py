"""裙层穿模计数：BVH 三角形重叠，唯一实现（模块名 skirt_collide，与 parts/skirt 的分件类区分）。

口径：三类面集由调用方按主导骨切好（裙 / 腿 / 躯干），本模块只负责建树与求交，
不做归属判定——归属属于 `core.rig`，这里只看几何。
"""
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# 腿面判定阈值与权重和的唯一实现在 `core.weight`（LEG_FACE_W / leg_face_weight）。
# 放那边而不是这里：weight.py 不依赖 bpy，能直接单测（tests/test_leg_face_weight.py）。
# 本模块只做 BVH 与面集求交，不做归属判定——所以阈值不在这里定义，避免两处并存。


def skirt_pairs(vs, sk_f, lg_f, tr_f):
    """返回 (裙×腿 对数, 裙×躯干 对数)。`vs` 为世界坐标，面集为三角形索引三元组列表。"""
    pts = [tuple(v) for v in vs]
    bS = BVHTree.FromPolygons(pts, sk_f, all_triangles=True)
    bL = BVHTree.FromPolygons(pts, lg_f, all_triangles=True)
    bT = BVHTree.FromPolygons(pts, tr_f, all_triangles=True)
    return len(bS.overlap(bL)), len(bS.overlap(bT))


def bvh_tris(vs, idx, with_faces=False):
    """把面集 `idx`（多边形顶点索引元组列表）炸成**独立三角形**后建树。

    顶点不复用：每个多边形拿自己的一份顶点（`vs` 仍是世界坐标），扇形三角化。
    这是"查任意两个面集是否相交"的通用件；`skirt_pairs` 那种按骨归属切好、
    共用一份顶点的三树求交是另一个口径，两者不要互相替代。
    """
    V, T = [], []
    M = [] if with_faces else None
    for it in idx:
        b = len(V)
        V.extend([tuple(vs[i]) for i in it])
        for k in range(1, len(it) - 1):
            T.append((b, b + k, b + k + 1))
            if with_faces:
                M.append(it)
    tree = BVHTree.FromPolygons(V, T, all_triangles=True)
    return (tree, M) if with_faces else tree


def collide(obj, fa, fb):
    """`obj` 按当前姿态求值（evaluated）后，两组面集求交，返回重叠对列表。

    这一段（depsgraph → to_mesh → matrix_world 乘法 → 建树求交 → to_mesh_clear）
    在四个脚本里各抄了一遍；差别只在调用方拿返回值的 `set()` 还是 `len()`，
    所以本函数返回**原始对列表**，去重与计数留给调用方。
    """
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        mw = ev.matrix_world
        vs = [mw @ v.co.copy() for v in me.vertices]
        return bvh_tris(vs, fa).overlap(bvh_tris(vs, fb))
    finally:
        ev.to_mesh_clear()


def self_overlap_pairs(vs, faces, tol=0.005):
    """自交面索引对集合：同一棵树上 `overlap(自身)`，滤掉三种假阳性后按 `(a,b)` 去重。

    过滤口径（三份旧实现逐字一致，只是有的漏了去重、有的漏了空输入保护）：
      1. `a >= b` 丢掉——overlap 是有序对，不去重会把每对算两次；
      2. 两面共享顶点（`set(ta) & set(tb)`）丢掉——贴边不是自交；
      3. 两面质心距离 > tol 丢掉——隔着壳的远交不算。
    返回 `(a, b)` 是 `faces` 列表下标；调用方可用它做静态/动态缺陷差分，
    不依赖数量是否恰好相等。
    """
    if not faces:
        return set()
    bvh = bvh_tris(vs, faces)
    seen = set()
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = faces[a], faces[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > tol:
            continue
        seen.add((a, b))
    return seen


def self_overlap(vs, faces, tol=0.005):
    """自交对数：`self_overlap_pairs` 的计数快照。"""
    return len(self_overlap_pairs(vs, faces, tol))


def clear_weights(body, me, idxs):
    """把 `idxs` 这些顶点身上**所有**顶点组权重清掉（裙件重建前的复位）。

    旧写法是两处脚本里各一份 `def clean()`，直接读模块全局 `body/me/skirtV`；
    这里把三样显式传入，避免同名同体却各绑一份全局。
    """
    for i in idxs:
        for g in list(me.vertices[i].groups):
            body.vertex_groups[g.group].remove([i])
