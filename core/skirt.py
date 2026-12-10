"""裙层穿模计数：BVH 三角形重叠，唯一实现。

口径：三类面集由调用方按主导骨切好（裙 / 腿 / 躯干），本模块只负责建树与求交，
不做归属判定——归属属于 `core.rig`，这里只看几何。
"""
from mathutils.bvhtree import BVHTree


def skirt_pairs(vs, sk_f, lg_f, tr_f):
    """返回 (裙×腿 对数, 裙×躯干 对数)。`vs` 为世界坐标，面集为三角形索引三元组列表。"""
    pts = [tuple(v) for v in vs]
    bS = BVHTree.FromPolygons(pts, sk_f, all_triangles=True)
    bL = BVHTree.FromPolygons(pts, lg_f, all_triangles=True)
    bT = BVHTree.FromPolygons(pts, tr_f, all_triangles=True)
    return len(bS.overlap(bL)), len(bS.overlap(bT))
