# -*- coding: utf-8 -*-
"""core/arm/armpit_rules.py — 腋下约束探针的候选筛选与自交对判据（纯 stdlib）。

从 `tools/rig/rig_armpit_constraint_probe.py` 拆出：袖骨/躯干骨集合、袖底候选
顶点筛选、袖面判定与 BVH overlap 对的去重/邻接排除/中心距判据。
BVH 构建、姿态驱动与渲染留在探针脚本。
"""
from __future__ import annotations

import math

TORSO = frozenset({
    "DEF-chest", "DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
    "DEF-spine.004", "DEF-spine.005", "DEF-spine.006", "DEF-neck", "DEF-pelvis",
})
SLEEVE = ("DEF-shoulder.", "DEF-upper_arm.")
PUSH_LIMIT = 0.030          # 单点最大推离 30mm（超过视为约束失效）
REST_Z = 0.782              # 袖底判据（rest 空间）
REST_Y = 0.16
CENTROID_NEAR = 0.004       # 自交对的中心距上限（超过不算"折在一处"）


def _xyz(p):
    if hasattr(p, "x"):
        return p.x, p.y, p.z
    return p[0], p[1], p[2]


def rest_candidate_ids(co, dom):
    """袖底候选顶点：袖骨支配、rest 高度低于 REST_Z、横向 |y| < REST_Y。"""
    out = []
    for i, p in enumerate(co):
        x, y, z = _xyz(p)
        if dom[i].startswith(SLEEVE) and z < REST_Z and abs(y) < REST_Y:
            out.append(i)
    return out


def is_sleeve_face(tri, dom):
    """三角面三个顶点都由袖骨支配。"""
    return all(dom[i].startswith(SLEEVE) for i in tri)


def _tri_center(vs, tri):
    s = [0.0, 0.0, 0.0]
    for i in tri:
        x, y, z = _xyz(vs[i])
        s[0] += x
        s[1] += y
        s[2] += z
    return (s[0] / 3.0, s[1] / 3.0, s[2] / 3.0)


def centroid_close(ca, cb, near=CENTROID_NEAR):
    """两个面中心距 ≤ near 判"折在一处"。接受 tuple/list 或带下标对象。"""
    return math.dist(_xyz(ca), _xyz(cb)) <= near


def dedupe_overlap_pairs(pairs, sel, vs, near=CENTROID_NEAR):
    """BVH overlap 对 → (自交对数, 参与面索引集合)。

    排除：a>=b 的重复/自反、共享顶点的相邻面、中心距 > near 的远离对；
    同一 (a,b) 只计一次。
    """
    faces, seen, cnt = set(), set(), 0
    for a, b in pairs:
        if a >= b:
            continue
        ta, tb = sel[a], sel[b]
        if set(ta) & set(tb):
            continue
        if not centroid_close(_tri_center(vs, ta), _tri_center(vs, tb), near):
            continue
        k = (a, b)
        if k in seen:
            continue
        seen.add(k)
        cnt += 1
        faces.add(a)
        faces.add(b)
    return cnt, faces