"""几何原语单一实现。seg_dist / nearest_bone / bone_A0 全仓唯一来源。

约定：所有坐标必须由调用方转成世界坐标后传入；本模块不做 object 变换。
"""
import math
from mathutils import Vector


def seg_dist(p, a, b):
    """点到线段的最短距离（t 夹 [0,1]）。"""
    d = b - a
    l2 = d.length_squared
    if l2 < 1e-12:
        return (p - a).length
    s = max(0.0, min(1.0, (p - a).dot(d) / l2))
    return (p - (a + d * s)).length


def nearest_bone(p, segs):
    """segs: {name: (head, tail)}；返回 (bone_name, dist)。"""
    best, bn = float("inf"), None
    for name, (h, t) in segs.items():
        d = seg_dist(p, h, t)
        if d < best:
            best, bn = d, name
    return bn, best


def bone_A0(co, head, tail, rad=0.40, tmin=0.15):
    """骨段可用性 A0：0.40L 圆柱内顶点数。正确绑定的骨必然贴网格走，收紧即空即为悬空骨。"""
    L = (tail - head).length
    if L < 1e-9:
        return 0
    u = (tail - head) / L
    n = 0
    for c in co:
        d = c - head
        t = max(0.0, min(L, d.dot(u)))
        if t / L < tmin:
            continue
        if (d - u * t).length <= rad * L:
            n += 1
    return n


def bone_available(co, head, tail, a0_min=50, ratio_max=0.30):
    """A0 判据 + 最近顶点/骨长 比值双条件。返回 dict 供门禁与报告共用。"""
    L = (tail - head).length or 1e-9
    a0 = bone_A0(co, head, tail)
    near = min((seg_dist(c, head, tail) for c in co), default=float("inf"))
    ok = (a0 >= a0_min) and (near / L <= ratio_max)
    return dict(a0=a0, near=near, ratio=near / L, L=L, ok=ok)


def sole_z(vs, foot_ids, sign):
    """支撑脚掌最低点（世界坐标 z）。只取 y*sign>0 那一侧的脚区顶点。

    `vs` 必须是**当前帧**的世界坐标（调用方先 evald）；`sign` 来自实测侧向
    （本件 L 在 y=+0.075，写死 L=负会量到另一只脚）。空集仍抛 ValueError，与旧实现同口径。
    """
    return min(vs[i].z for i in foot_ids if vs[i].y * sign > 0)
