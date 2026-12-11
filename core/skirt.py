"""裙层穿模计数：BVH 三角形重叠，唯一实现。

口径：三类面集由调用方按主导骨切好（裙 / 腿 / 躯干），本模块只负责建树与求交，
不做归属判定——归属属于 `core.rig`，这里只看几何。
"""
import bpy
from mathutils.bvhtree import BVHTree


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
