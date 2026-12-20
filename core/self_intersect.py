# -*- coding: utf-8 -*-
"""core/self_intersect.py — 通用网格自交检测（件内 self-intersection + 件间 interpenetration）

## 为什么单独一个模块

仓库原有的穿插检测都是**领域特化**的：`hair_cross.py` 管头发扫过身体、
`armpit_constraint_probe.py` 管腋下压缩。没有「这件网格自己跟自己相交」的通用判据。

`trimesh.is_watertight` 不解决这个问题：水密只说明没有边界边，
一个自交的球是水密的，一个自交的白模也是。二者是不同的拓扑事实。

## 算法

1. **三角化**：OBJ 可能有四边形/多边形，先扇形三角化（`_tri_fan`）。
2. **粗筛（broad phase）**：按三角形 AABB 做空间哈希，同桶内两两配对。
   桶边长取中位边长 × `CELL_FACTOR`；候选超过 `MAX_CANDIDATES` 直接报
   `CANDIDATE_OVERFLOW` 而不是静默截断——静默截断就是假绿。
3. **邻接过滤**：共享任意顶点的两个三角形跳过（那是最正常的邻接）。
4. **精判（narrow phase）**：边-三角形相交（Möller–Trumbore），双向各 3 条边。
   任一顶点严格穿过对方内部 → `TRANSVERSE`；只贴面 → `CONTACT`；
   都不穿但共面且投影重叠 → `COPLANAR_OVERLAP`。
5. **证据**：面号、类型、交点、涉及分量、容差、候选数——可复现，不是布尔值。

## 四个陷阱的处理（逐条对应）

| 陷阱 | 本实现 |
|---|---|
| 邻接误报 | 共享顶点直接跳过（不是「距离很近就跳过」） |
| 共面漏报 | 共面单独判 `COPLANAR_OVERLAP`，并做 2D 投影 SAT |
| 世界坐标 | 本模块只吃**已变换到世界坐标**的顶点；OBJ/GLB 读取端负责对齐 |
| 容差写死 | `eps = 对角线 × eps_rel`，并把实际 eps 写进报告 |

## 件内 vs 件间必须分开

`check_parts({name: (verts, faces)})` 分别输出：
  · `self`  —— 每个件自己跟自己的面相交
  · `inter` —— 两个不同件之间的穿插
合成一个数字会让「拆件没拆干净」和「白模自己卷了」变成同一个指标，无法分派责任人。
"""
from __future__ import annotations
import itertools
import os

import numpy as np

CELL_FACTOR = 2.0          # 粗筛桶边长 = 中位边长 × 该系数
MAX_CANDIDATES = 4_000_000 # 同桶候选总对预算：超出即报不完整。
                           # 不是 40 万：90k 面件有 364 万同桶对（其中只 21 万需要精判），
                           # 40 万会把「精判 5.8%」误当成「跑完了」。
                           # 真正的时间闸门是 g1gate 的 SELF_INTERSECT_MAX_TRI。
DEFAULT_EPS_REL = 1e-6     # 容差 = 包围盒对角线 × 该系数
BARY_INSIDE = 0.01         # 交线落点距三角形边界的最小重心距离（低于此算「扎在边上」）
DEGENERATE_RATIO = 1e-12   # 2*面积/最长边² 低于此视为共线（退化），不参与精判
# 风险分级阈值（占包围盒对角线的比例）。**临时值，资产侧未拍板**：
# 外部评审建议不要用固定 1% 做通用标准，还应考虑局部面片尺度、可见性、
# 是否处于形变区。这里只在证据上加 severity 字段，**不改 status**——
# 避免「判定」和「风险画像」互相污染。
SHALLOW_DEPTH_REL = 1e-3
# 判据是「max(重心A, 重心B) > BARY_INSIDE」而不是「两者都 >」：
# 三角-三角相交时，交线天然会落在**一个三角形的内部、另一个的边上**（因为交线是边界切出来的）。
# 要求两者都在内部，会把绝大多数真实穿模降级成「扎边」——2026-12-13 用尖刺穿面例实测撞到。


# ── 几何基元 ────────────────────────────────────────────────────────────
def _tri_fan(face):
    """扇形三角化：3 顶点原样返回，n 边形拆成 n-2 个三角形（保持绕向）。"""
    if len(face) == 3:
        return [tuple(face)]
    return [(face[0], face[i], face[i + 1]) for i in range(1, len(face) - 1)]


def triangulate(faces):
    """1-based 面表（OBJ 契约）→ 0-based 三角形数组 (m, 3) int32。"""
    out = []
    for f in faces:
        for t in _tri_fan([int(x) - 1 for x in f]):
            out.append(t)
    return np.asarray(out, dtype=np.int32).reshape(-1, 3)


def _seg_tri_hit(p1, p2, v0, v1, v2, eps_len, tol_dim=1e-9):
    """Möller–Trumbore：线段 p1→p2 与三角形 (v0,v1,v2) 的关系。

    **容差必须分量纲**（2026-12-13 实测踩坑）：`eps_len` 是长度（与模型尺度相关），
    只能用于「几条法线是否平行」；而 u / v / t 是**无量纲参数**，拿去跟长度比会让
    1e6 尺度下 eps≈5.6 把所有 t∈[0,1] 都放过，真实穿透被判成接触。

    返回 (kind, t, point)：kind ∈ {"through", "touch", None}
      through —— 交点严格在三角形内部且在线段内部
      touch   —— 落在三角形边界或线段端点（单独的 touch 不足以定穿透，见 check_mesh）

    性能（2026-12-16）：逐分量纯 Python 浮点，与原 np.cross/np.dot 版逐式相同。
    v3 上 si_split 的 profile 里本函数占 64.9/95.2 s，大头是 np.cross 对 3 维向量的
    moveaxis / normalize_axis_tuple 调度开销（12M 次），不是算术本身。
    """
    p1x, p1y, p1z = float(p1[0]), float(p1[1]), float(p1[2])
    p2x, p2y, p2z = float(p2[0]), float(p2[1]), float(p2[2])
    v0x, v0y, v0z = float(v0[0]), float(v0[1]), float(v0[2])
    v1x, v1y, v1z = float(v1[0]), float(v1[1]), float(v1[2])
    v2x, v2y, v2z = float(v2[0]), float(v2[1]), float(v2[2])
    dx, dy, dz = p2x - p1x, p2y - p1y, p2z - p1z
    e1x, e1y, e1z = v1x - v0x, v1y - v0y, v1z - v0z
    e2x, e2y, e2z = v2x - v0x, v2y - v0y, v2z - v0z
    n1 = (e1x * e1x + e1y * e1y + e1z * e1z) ** 0.5
    n2 = (e2x * e2x + e2y * e2y + e2z * e2z) ** 0.5
    if n1 <= 0 or n2 <= 0:
        return None, 0.0, None
    hx = dy * e2z - dz * e2y
    hy = dz * e2x - dx * e2z
    hz = dx * e2y - dy * e2x
    det = e1x * hx + e1y * hy + e1z * hz
    # |det|/(n1·n2) = 两三角形相对姿态的尺度（长度量纲），与 eps_len 同量纲才可比
    if abs(det) / (n1 * n2) < eps_len:
        return None, 0.0, None
    inv = 1.0 / det
    sx, sy, sz = p1x - v0x, p1y - v0y, p1z - v0z
    u = (sx * hx + sy * hy + sz * hz) * inv
    if u < -tol_dim or u > 1 + tol_dim:
        return None, 0.0, None
    qx = sy * e1z - sz * e1y
    qy = sz * e1x - sx * e1z
    qz = sx * e1y - sy * e1x
    v = (dx * qx + dy * qy + dz * qz) * inv
    if v < -tol_dim or u + v > 1 + tol_dim:
        return None, 0.0, None
    t = (e2x * qx + e2y * qy + e2z * qz) * inv
    if t < -tol_dim or t > 1 + tol_dim:
        return None, 0.0, None
    pt = np.array([p1x + t * dx, p1y + t * dy, p1z + t * dz])
    on_edge = (u <= tol_dim or v <= tol_dim or u + v >= 1 - tol_dim
               or t <= tol_dim or t >= 1 - tol_dim)
    return ("touch" if on_edge else "through"), float(t), pt


def _cross_norm(ax, ay, az, bx, by, bz):
    """|a×b| 的逐分量标量实现（3 维小向量的 np.cross 调度开销远大于算术本身）。"""
    cx = ay * bz - az * by
    cy = az * bx - ax * bz
    cz = ax * by - ay * bx
    return (cx * cx + cy * cy + cz * cz) ** 0.5


def _bary_min(pt, tri):
    """点到三角形的重心坐标最小值：≈0 表示落在边上，1/3 表示在正中心。"""
    v0, v1, v2 = tri
    px, py, pz = float(pt[0]), float(pt[1]), float(pt[2])
    v0x, v0y, v0z = float(v0[0]), float(v0[1]), float(v0[2])
    v1x, v1y, v1z = float(v1[0]), float(v1[1]), float(v1[2])
    v2x, v2y, v2z = float(v2[0]), float(v2[1]), float(v2[2])
    total = _cross_norm(v1x - v0x, v1y - v0y, v1z - v0z, v2x - v0x, v2y - v0y, v2z - v0z) / 2
    if total <= 0:
        return 0.0
    parts = [
        _cross_norm(v1x - px, v1y - py, v1z - pz, v2x - px, v2y - py, v2z - pz) / 2,
        _cross_norm(v2x - px, v2y - py, v2z - pz, v0x - px, v0y - py, v0z - pz) / 2,
        _cross_norm(v0x - px, v0y - py, v0z - pz, v1x - px, v1y - py, v1z - pz) / 2,
    ]
    return min(parts) / total


def _in_tri(pt, tri, eps=1e-12):
    """点（须已投影到三角形平面）是否在三角形内。

    不能用 `_bary_min` 判：它对子三角形面积取**绝对值**，所以「离边界多远」
    是对的，「在不在里面」是错的——外部的点三块面积和大于总面积，最小值仍可能为正。
    这里用 2D 有符号叉积：三点同号才在内。
    """
    v0, v1, v2 = tri
    px, py, pz = float(pt[0]), float(pt[1]), float(pt[2])
    v0x, v0y, v0z = float(v0[0]), float(v0[1]), float(v0[2])
    v1x, v1y, v1z = float(v1[0]), float(v1[1]), float(v1[2])
    v2x, v2y, v2z = float(v2[0]), float(v2[1]), float(v2[2])
    e1x, e1y, e1z = v1x - v0x, v1y - v0y, v1z - v0z
    e2x, e2y, e2z = v2x - v0x, v2y - v0y, v2z - v0z
    nx = e1y * e2z - e1z * e2y
    ny = e1z * e2x - e1x * e2z
    nz = e1x * e2y - e1y * e2x
    ln = (nx * nx + ny * ny + nz * nz) ** 0.5
    if ln <= 0:
        return False
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if ax >= ay and ax >= az:                 # 与 np.argmax 同：并列取先出现的最大分量
        p2 = (py, pz)
        t2 = ((v0y, v0z), (v1y, v1z), (v2y, v2z))
    elif ay >= az:
        p2 = (px, pz)
        t2 = ((v0x, v0z), (v1x, v1z), (v2x, v2z))
    else:
        p2 = (px, py)
        t2 = ((v0x, v0y), (v1x, v1y), (v2x, v2y))

    def c2(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    s = [c2(t2[i], t2[(i + 1) % 3], p2) for i in range(3)]
    tol = eps * max(ln, 1.0)
    return all(x >= -tol for x in s) or all(x <= tol for x in s)


def _penetration_components(pa, pb, eps):
    """沿法线方向的有符号穿透分量：→ (depth, pen, out)。

    `depth` 是历史口径 = max(pen, out)：取 A 的顶点到 B 所在平面的有符号距离，
    双向取绝对值最大。**它把「扎进对方体内」(pen, 负侧) 与「凸出到对方外侧」
    (out, 正侧) 混在同一个数里**——2026-12-16 特莉波卡袜壳实测：#0×#15 53 对
    reported>5 mm 里 48 对由外凸顶点主导，真穿透 pen<5 mm。`pen` 才是「穿进
    别人体内多深」，`out` 是「从对方平面向外凸出多少」。

    门槛与旧实现一致：只有「两侧都有顶点」才算真正跨越（d.min() < -eps 且
    d.max() > eps），且顶点投影须落在三角形内（`_in_tri`）。
    """
    best_depth = 0.0
    best_pen = 0.0
    best_out = 0.0

    def _into(t_from, t_plane):
        nonlocal best_depth, best_pen, best_out
        ax, ay, az = float(t_plane[0][0]), float(t_plane[0][1]), float(t_plane[0][2])
        bx, by, bz = float(t_plane[1][0]), float(t_plane[1][1]), float(t_plane[1][2])
        cx, cy, cz = float(t_plane[2][0]), float(t_plane[2][1]), float(t_plane[2][2])
        e1x, e1y, e1z = bx - ax, by - ay, bz - az
        e2x, e2y, e2z = cx - ax, cy - ay, cz - az
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        ln = (nx * nx + ny * ny + nz * nz) ** 0.5
        if ln <= 0:
            return None
        ux, uy, uz = nx / ln, ny / ln, nz / ln
        vals = []
        for i in range(3):
            rx, ry, rz = float(t_from[i][0]) - ax, float(t_from[i][1]) - ay, float(t_from[i][2]) - az
            vals.append(rx * ux + ry * uy + rz * uz)
        if not (min(vals) < -eps and max(vals) > eps):
            return None                     # 不跨越平面，就不是穿透
        # 只看平面不够：无限平面会让「在旁边但同样跨 z=0」的片也算进深度。
        # 必须把顶点投影到平面后**落在三角形内**才算真正扎进去。
        for i in range(3):
            di = vals[i]
            px, py, pz = float(t_from[i][0]), float(t_from[i][1]), float(t_from[i][2])
            proj = (px - di * ux, py - di * uy, pz - di * uz)
            if _in_tri(proj, t_plane, eps):
                val = di
                best_depth = max(best_depth, abs(val))
                if val < 0:
                    best_pen = max(best_pen, -val)
                elif val > 0:
                    best_out = max(best_out, val)

    _into(pa, pb)
    _into(pb, pa)
    return best_depth, best_pen, best_out


def _penetration_depth(pa, pb, eps):
    """沿法线方向的最大穿透深度（长度量纲，历史口径 max(pen,out)）。

    **不是** `line_len`。`line_len` 是交线几何长度，两片平行的薄片斜着插进
    对方时，交线可以很长而穿透很浅；反过来一条细杆扎进薄壳，交线极短但
    法向深度可以很深。两者是不同的量，混用会给出错误的严重度画像
    （2026-12-13 外部评审明确指出）。

    要分开真穿透与外凸时用 `_penetration_components`（本函数只返回其第一项）。
    """
    return _penetration_components(pa, pb, eps)[0]


def _evidence_length(value):
    """Keep the usual precision, but do not serialize a measurement as zero."""
    return round(value, 6) or float(value)


def _pair_kind(pa, pb, eps):
    """一对不相邻三角形的关系判定。返回 (kind, pos)。

    关键（2026-12-13 实测）：同构立方体互相穿插时，交线会**恰好落在三角形剖分边上**，
    每条边-三角形命中都只报 `touch`。只看单次命中会把真实穿透判成接触。
    所以：收集双向全部命中点，/**两个命中点距离 > eps ⇒ 交线是线段 ⇒ 穿透**；
    只有一个点才是接触。
    """
    hits_pts = []                                   # [(kind, pt)]，双向全部命中
    for tri_a, tri_b in ((pa, pb), (pb, pa)):
        for i in range(3):
            k, _t, pt = _seg_tri_hit(tri_a[i], tri_a[(i + 1) % 3],
                                     tri_b[0], tri_b[1], tri_b[2], eps)
            if k in ("through", "touch"):
                hits_pts.append((k, pt))
    if not hits_pts:
        return None, None, None

    through = [pt for k, pt in hits_pts if k == "through"]
    touches = [pt for k, pt in hits_pts if k == "touch"]

    def _farthest(ps):
        best_d, best = 0.0, None
        for p, q in itertools.combinations(ps, 2):
            ex_, ey_, ez_ = float(p[0]) - float(q[0]), float(p[1]) - float(q[1]), float(p[2]) - float(q[2])
            d = (ex_ * ex_ + ey_ * ey_ + ez_ * ez_) ** 0.5
            if best is None or d > best_d:      # 注意 sum==0 时也必须取到一对
                best_d, best = d, (p, q)
        return best_d, best

    if through:
        # 有边真的穿进面内部：这一档必然 ≥ EDGE_PIERCE，bary 决定是否 TRANSVERSE。
        # 2026-12-13 修：原实现「遇到第一个 through 就 break」，于是 TRANSVERSE 的
        # line_len 恒为 None——文档写「收集全部命中点」，代码只收一个点。
        # 现在收全量再取最远两点，line_len 有值（单点扎入时为 0，表示「测了，长度是 0」）。
        ref = through[0]
        bx = max(_bary_min(ref, pa), _bary_min(ref, pb))
        d, _seg = _farthest([pt for _, pt in hits_pts])
        depth, pen, out = _penetration_components(pa, pb, eps)
        ex = dict(bary=round(float(bx), 4),
                  line_len=_evidence_length(d) if d > eps else 0.0,
                  depth=_evidence_length(depth),
                  pen_depth=_evidence_length(pen), out_depth=_evidence_length(out),
                  via="edge" if d <= eps else "edge_segment",
                  hits=len(hits_pts))
        # The edge-ray can report an interior hit even when this pair supplies
        # neither a segment above tolerance nor a measurable depth. Keep the
        # point as a contact candidate, not as evidence of edge penetration.
        if bx <= BARY_INSIDE and d <= eps and depth == 0.0:
            ex["via"] = "tangent"
            return "CONTACT", ref, ex
        return ("TRANSVERSE" if bx > BARY_INSIDE else "EDGE_PIERCE"), ref, ex

    if len(touches) < 2:
        return "CONTACT", touches[0], dict(bary=0.0, line_len=None, via="point", hits=1)

    # 交线是线段。**还需证明两者各自跨越对方的平面**，否则只是贴着同一条线。
    # 反例（2026-12-13 实测）：竖直三角形的最低边贴在平面上，交线长 1.0，
    # 只看线段长度会把它判成穿透——它是面贴合，不是穿模。
    def _crosses(pa_, pb_):
        ax, ay, az = float(pb_[0][0]), float(pb_[0][1]), float(pb_[0][2])
        e1x, e1y, e1z = float(pb_[1][0]) - ax, float(pb_[1][1]) - ay, float(pb_[1][2]) - az
        e2x, e2y, e2z = float(pb_[2][0]) - ax, float(pb_[2][1]) - ay, float(pb_[2][2]) - az
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        ln = (nx * nx + ny * ny + nz * nz) ** 0.5
        if ln <= 0:
            return False
        ux, uy, uz = nx / ln, ny / ln, nz / ln
        vals = [((float(pa_[i][0]) - ax) * ux + (float(pa_[i][1]) - ay) * uy + (float(pa_[i][2]) - az) * uz)
                for i in range(3)]
        return bool(min(vals) < -eps and max(vals) > eps)

    if _crosses(pa, pb) and _crosses(pb, pa):
        ll, seg = _farthest(touches)
        # 门槛（2026-12-13 字段普查实测）：90k 件 11 012 条 EDGE_PIERCE 里
        # **10 909 条（99.1%）交线长度 = 0**——两片在同一点相切，不是穿透。
        # `_crosses` 只证明「两平面互相切割」，不证明「交线有长度」。
        # 这个门槛在补 line_len 字段之前立不起来（那时 line_len 恒 None，判据
        # 没法用）；补了字段却没补门槛，于是 99.1% 的数一直是假的。
        if ll <= eps:
            return "CONTACT", touches[0], dict(bary=0.0, line_len=0.0,
                                               via="tangent", hits=len(hits_pts))
        mid = (seg[0] + seg[1]) / 2
        # 交线必须**真的从两个三角形内部穿过**。仅落在边界（重心坐标 ≈0）时
        # 是「边扎进面」——Tripo 直出件里大量重叠薄片，这一档算 WARN 不算穿模。
        bxa = _bary_min(mid, pa)
        bxb = _bary_min(mid, pb)
        # 临界量必须进证据：「正好越过 0.01」与「整条边扎透」在报告里要能分开看，
        # 否则阈值一改，穿模数的来源就查不清了（不调阈值让自己好看，把分布摆出来）。
        depth, pen, out = _penetration_components(pa, pb, eps)
        ex = dict(bary=round(float(max(bxa, bxb)), 4), line_len=_evidence_length(ll),
                  depth=_evidence_length(depth),
                  pen_depth=_evidence_length(pen), out_depth=_evidence_length(out),
                  via="segment", hits=len(hits_pts))
        return ("TRANSVERSE" if max(bxa, bxb) > BARY_INSIDE else "EDGE_PIERCE"), mid, ex
    return "CONTACT", touches[0], dict(bary=0.0, line_len=None, via="point", hits=len(hits_pts))


def _proj2d(tri, axis_drop):
    """丢掉法线主分量，投影到 2D。"""
    keep = [i for i in range(3) if i != axis_drop]
    return tri[:, keep]


def _tri2d_overlap(a2, b2, eps):
    """2D 三角形重叠（SAT 6 轴）；用于共面判定。"""
    def axes(t):
        res = []
        for i in range(3):
            e = t[(i + 1) % 3] - t[i]
            n = np.array([-e[1], e[0]])
            ln = np.linalg.norm(n)
            if ln > 1e-30:
                res.append(n / ln)
        return res

    for ax in axes(a2) + axes(b2):
        pa, pb = a2 @ ax, b2 @ ax
        if pa.max() < pb.min() + eps or pb.max() < pa.min() + eps:
            return False
    return True


def _poly_area2d(poly):
    """2D 多边形面积（鞋带公式），返回绝对值。"""
    x, y = poly[:, 0], poly[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def _clip2d_overlap_area(a2, b2):
    """两 2D 三角形重叠面积（Sutherland–Hodgman 裁剪）。

    存在的理由：共面重叠原先只有「有没有重叠」的布尔 + 一个位置。
    「叠了 1% 还是 90%」这个量级直接决定处置（微重叠可以留、大面重叠必须删）——
    只给布尔值是又一种「分类对、证据缺」。
    """
    def clip(subject, clipper):
        out = list(subject)
        n = len(clipper)
        for i in range(n):
            if not out:
                return np.zeros((0, 2))
            a, b = clipper[i], clipper[(i + 1) % n]
            e = b - a
            side = lambda pt: e[0] * (pt[1] - a[1]) - e[1] * (pt[0] - a[0])   # noqa: E731
            out2 = []
            m = len(out)
            for j in range(m):
                cur, nxt = out[j], out[(j + 1) % m]
                sc, sn = side(cur), side(nxt)
                if sc >= 0:
                    out2.append(cur)
                if (sc >= 0) != (sn >= 0):
                    t = sc / (sc - sn)
                    out2.append(cur + (nxt - cur) * t)
            out = out2
        return np.array(out) if out else np.zeros((0, 2))

    # 统一成逆时针，否则裁剪方向会把结果裁空
    def ccw(p):
        return p if _signed2d(p) > 0 else p[::-1].copy()

    def _signed2d(p):
        x, y = p[:, 0], p[:, 1]
        return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2

    inter = clip(ccw(np.asarray(a2, float)), ccw(np.asarray(b2, float)))
    if len(inter) < 3:
        return 0.0
    return _poly_area2d(inter)

# ── 单件/多件检测 ────────────────────────────────────────────────────────
def _as_xyz(verts):
    if isinstance(verts, tuple):                       # (xs, ys, zs) 契约
        xs, ys, zs = verts
        return np.column_stack([np.asarray(xs, float), np.asarray(ys, float), np.asarray(zs, float)])
    return np.asarray(verts, dtype=float)


def _degenerate_mask(tri_pts, eps):
    """退化三角形 = 顶点重合 / 三点共线。

    为什么必须单独挑出来，而不是让它们走正常流程：
      共线三角形的法线是 0 向量，Möller–Trumbore 的 `det` 趋近 0，
      `u/v/t` 会算出任意值——命中的是浮点噪声，不是几何事实。
      它们还会在共面判据里被 `lna > 1e-30` 挡掉，最后落到 CONTACT，
      把「这片面本身是坏的」混进「两个面贴在一起」的统计里。

    判据用相对值：`2*面积 / 最长边²`。共线 → 1e-15 量级；正常细长三角形
    ~1e-3。绝对阈值（`面积 < eps²`）在 1e6 尺度下几乎不触发，不能用。
    """
    e0 = tri_pts[:, 1] - tri_pts[:, 0]
    e1 = tri_pts[:, 2] - tri_pts[:, 0]
    e2 = tri_pts[:, 2] - tri_pts[:, 1]
    area2 = np.linalg.norm(np.cross(e0, e1), axis=1)          # = 2 * 面积
    lmax = np.maximum(np.linalg.norm(e0, axis=1),
                      np.maximum(np.linalg.norm(e1, axis=1),
                                 np.linalg.norm(e2, axis=1)))
    ratio = area2 / np.maximum(lmax * lmax, 1e-300)
    return (lmax < eps) | (ratio < DEGENERATE_RATIO)


def _degen_reason(p, eps):
    """退化原因。分开命名，因为修法不同：顶点重合要合并，三点共线要补面。"""
    e = [p[1] - p[0], p[2] - p[0], p[2] - p[1]]
    lens = [float(np.linalg.norm(x)) for x in e]
    if min(lens) < eps:
        return "duplicate_vertex"
    return "collinear"


def validate_finding(f):
    """一条缺陷记录的证据完整性。返回问题列表；空列表 = 合规。

    ## 为什么需要它

    2026-12-13 事故：259 处 TRANSVERSE 的 `line_len` 全部是 None，分类结果对、
    证据字段根本没生成。测试只验了「分类对不对」，没验「证据在不在」——
    于是 `kind` 和 `evidence` 走的是两条不同的路径，而没人发现。

    规则：**`kind` 与它引用的证据必须由同一次精判产出**，不能一个来自分类分支、
    另一个靠事后猜补。所以这里查的是「该有的字段在不在、值是不是 None」。

    `None` 和 `0` 必须分开：`line_len=0` 表示「测了，长度是 0（单点扎入）」，
    `None` 表示「没测/不适用」。前者是证据，后者是缺失。
    """
    t = f.get("type")
    p = []
    if f.get("face_a") is None:
        p.append("face_a 缺失")

    if t in ("TRANSVERSE", "EDGE_PIERCE"):
        if not f.get("via"):
            p.append("via 缺失（无法判断是 edge 还是 segment 路径出的结论）")
        if "line_len" not in f:
            p.append("line_len 字段不存在")
        elif f["line_len"] is None:
            p.append("line_len=None：分类说穿透/扎边，证据却没给长度")
        if f.get("bary") is None:
            p.append("bary 缺失（无法复核是否只差一点越过阈值）")
        if "depth" not in f:
            p.append("depth 缺失（line_len 是交线长度，不是穿透深度，两者不能互替）")
        # 2026-12-16：depth=max(pen,out) 把真穿透与外凸混在一起（#0×#15 53 对里
        # 48 对由外凸主导）。证据必须把两个有符号分量分开给，且 depth 必须与
        # max(pen,out) 自洽——缺一个就退回「一个数说不清是哪一侧」。
        if f.get("pen_depth") is None:
            p.append("pen_depth 缺失（真穿透与外凸必须分开）")
        if f.get("out_depth") is None:
            p.append("out_depth 缺失（真穿透与外凸必须分开）")
        try:
            dd, pp_, oo_ = float(f.get("depth")), float(f.get("pen_depth")), float(f.get("out_depth"))
            if abs(dd - max(pp_, oo_)) > 1e-5:
                p.append("depth 与 max(pen_depth,out_depth) 不一致")
        except (TypeError, ValueError):
            if f.get("pen_depth") is not None and f.get("out_depth") is not None:
                p.append("depth/pen_depth/out_depth 非数值")
        # 门槛（2026-12-13 字段普查）：EDGE_PIERCE 说「边真的穿进去了」，那就必须
        # 有穿透量。line_len=0 且 depth=0 意味着「在一点相切」——那是 CONTACT。
        # 90k 件改前 11 012 条 EDGE_PIERCE 里 10 909 条踩这条，99.1% 是假的。
        # 只对 EDGE_PIERCE 报：TRANSVERSE 另有 bary>BARY_INSIDE 的门槛，
        # 这里是补 EDGE_PIERCE 的「零门槛」缺口，不越界改 TRANSVERSE 的口径。
        if (t == "EDGE_PIERCE" and f.get("line_len") == 0 and f.get("depth") == 0):
            p.append("line_len 与 depth 都是 0：一点相切不是穿透（应判 CONTACT）")

    elif t == "COPLANAR_OVERLAP":
        # 共面重叠的证据是「平面距离 + 2D 投影重叠量」，不是 bary/line_len
        if f.get("bary") is None and f.get("overlap_measure") is None:
            p.append("共面重叠缺证据（bary 与 overlap_measure 都空）")

    elif t == "CONTACT":
        if not f.get("via"):
            p.append("via 缺失（接触点还是接触线？）")

    elif t == "DEGENERATE_GEOMETRY":
        if not f.get("reason"):
            p.append("reason 缺失（duplicate_vertex 和 collinear 修法不同）")
        if f.get("face_b") is not None:
            p.append("退化面是「单面自身」的问题，不该有 face_b")
    else:
        p.append(f"未知类型 {t!r}")
    return p


def summarize_depth(findings, *, scale, limits, incomplete=False):
    """分档与定位样本共用原始读数；输入按检测器顺序，深度相等时保持该顺序。

    口径与 g1gate._si_depth_bands 一致：真穿透优先取 pen_depth（旧证据缺字段才回落 depth）；
    外凸 out_depth 单独计入 out_bulge / out_only，不冒充深穿。
    """
    import heapq
    import math

    shallow, mid, deep = limits
    bands = {"deep": 0, "mid": 0, "shallow": 0, "touch": 0, "max_mm": 0.0,
             "out_bulge": 0, "out_only": 0, "max_out_mm": 0.0}
    heights = []
    locations = []
    for hit in findings:
        if hit.get("face_b") is None or hit.get("type") not in ("TRANSVERSE", "EDGE_PIERCE"):
            continue
        raw = hit.get("pen_depth")
        if raw is None:
            raw = hit.get("depth")
        if raw is None or not math.isfinite(float(raw)):
            incomplete = True
            continue
        d = float(raw) * scale
        od = float(hit.get("out_depth") or 0.0) * scale
        bands["max_mm"] = max(bands["max_mm"], d)
        bands["max_out_mm"] = max(bands["max_out_mm"], od)
        if od >= deep:
            bands["out_bulge"] += 1
            if d < deep:
                bands["out_only"] += 1
        if d >= deep:
            bands["deep"] += 1
            if hit.get("position"):
                heights.append(float(hit["position"][1]))
        elif d >= mid:
            bands["mid"] += 1
        elif d >= shallow:
            bands["shallow"] += 1
        else:
            bands["touch"] += 1
        if d >= mid:
            locations.append((round(d, 2), hit, od))
    heights.sort()
    bands["deep_y"] = (round(heights[0], 3), round(heights[-1], 3)) if heights else None
    bands["deep_y_med"] = round(heights[len(heights) // 2], 3) if heights else None
    bands["incomplete"] = bool(incomplete)
    top = []
    for d, hit, od in heapq.nlargest(5, locations, key=lambda item: item[0]):
        top.append({"face_a": hit["face_a"], "face_b": hit["face_b"], "type": hit["type"],
                    "position": hit.get("position"),
                    "depth_mm": round(float(hit.get("depth") or 0.0) * scale, 2),
                    "pen_mm": round(d, 2), "out_mm": round(od, 2)})
    return {"bands": bands, "top": top}


def _broad_limit_result(n, stage):
    return dict(check="mesh_self_intersection", status="UNVERIFIED",
                triangles=int(n), candidate_overflow=True, candidate_pairs_tested=0,
                candidate_counts_complete=False, broad_limit_stage=stage, evidence=[])


def check_mesh(verts, faces, *, eps_rel=DEFAULT_EPS_REL, only=None, max_report=200,
               max_candidates=MAX_CANDIDATES, depth_summary_spec=None, max_broad_work=None,
               record_face_order=False):
    """单件自交。返回 dict（含证据与容差），不是布尔值。

    `only` 可给三角形子集（0-based 下标）只查这些——供探针与分块排查。
    `max_broad_work` 为可选的桶写入与桶内对访问总上限；超限不产生完整判词。
    """
    V = _as_xyz(verts)
    T = triangulate(faces)
    if only is not None:
        T = T[np.asarray(only, dtype=int)]
    n = len(T)
    lo = V.min(0)
    diag = float(np.linalg.norm(V.max(0) - lo))
    eps = max(diag, 1e-12) * eps_rel

    if n < 2:
        # 单面也要查退化：一面零面积同样是资产缺陷，早退不能当「无从相交」放过去。
        tp = V[T] if n else np.zeros((0, 3, 3))
        bad = _degenerate_mask(tp, eps) if n else np.zeros(0, bool)
        n_bad = int(bad.sum())
        ev = [dict(face_a=int(i), face_b=None, type="DEGENERATE_GEOMETRY",
                   position=[round(float(x), 6) for x in tp[i].mean(0)],
                   reason=_degen_reason(tp[i], eps))
              for i in np.flatnonzero(bad)[:max_report]]
        return dict(check="mesh_self_intersection", status="WARN" if n_bad else "PASS",
                    triangles=int(n), degenerate_faces=n_bad, eps=float(eps),
                    note="三角形不足两个，无从相交" + ("；但有退化面" if n_bad else ""),
                    evidence=ev, evidence_truncated=n_bad > max_report)

    tri_pts = V[T]                                     # (n,3,3)
    bad = _degenerate_mask(tri_pts, eps)
    n_bad = int(bad.sum())
    dead = set(np.flatnonzero(bad).tolist())           # 退化面：不建桶、不配对
    aabb_min = tri_pts.min(1)
    aabb_max = tri_pts.max(1)

    # ── 粗筛：空间哈希 ──
    elen = np.linalg.norm(tri_pts[:, 0] - tri_pts[:, 1], axis=1)
    cell = float(np.median(elen)) * CELL_FACTOR
    cell = max(cell, diag * 1e-6) if diag > 0 else 1.0
    keys = np.floor(aabb_min / cell).astype(np.int64)
    keys2 = np.floor(aabb_max / cell).astype(np.int64)

    if max_broad_work is not None:
        # Count memberships before expanding cell ranges. Python ints avoid overflow in products.
        broad_work = 0
        for i in range(n):
            if i not in dead:
                x, y, z = (int(hi) - int(lo) + 1 for lo, hi in zip(keys[i], keys2[i]))
                broad_work += x * y * z
                if broad_work > max_broad_work:
                    return _broad_limit_result(n, "bucket_memberships")

    buckets: dict = {}
    for i in range(n):
        if i in dead:
            continue
        for ix in range(keys[i, 0], keys2[i, 0] + 1):
            for iy in range(keys[i, 1], keys2[i, 1] + 1):
                for iz in range(keys[i, 2], keys2[i, 2] + 1):
                    buckets.setdefault((ix, iy, iz), []).append(i)

    if max_broad_work is not None:
        for members in buckets.values():
            broad_work += len(members) * (len(members) - 1) // 2
            if broad_work > max_broad_work:
                return _broad_limit_result(n, "bucket_pair_visits")

    # ── 候选枚举与精判合一：逐桶处理，用「字典序最小共现桶」去重 ──
    # 不建全局 pair 表，也不建全局 seen。
    #
    # 依据：一对三角形的共现桶 = 两 AABB 逐轴区间之交的笛卡尔积；
    # 该积的**字典序最小元素** = 逐轴 max(min格[a], min格[b])。
    # 于是同一对只会在它自己的最小共现桶里被处理一次，O(1) 判定，无表。
    #
    # 2026-12-13 实测（90k 面件，364 万候选）：
    #   pairs 列表 + seen set 版峰值 +676MB；
    #   本版无全局对表，内存增量归零。
    cap = int(max_candidates) if max_candidates is not None else None
    kx = keys[:, 0].tolist()
    ky = keys[:, 1].tolist()
    kz = keys[:, 2].tolist()
    tset = [frozenset(t) for t in T.tolist()]          # 邻接判定用，比每对建 set 快
    aminx = aabb_min[:, 0].tolist(); amaxx = aabb_max[:, 0].tolist()
    aminy = aabb_min[:, 1].tolist(); amaxy = aabb_max[:, 1].tolist()
    aminz = aabb_min[:, 2].tolist(); amaxz = aabb_max[:, 2].tolist()

    hits = []
    total_cand = 0          # 桶内去重后的全部对
    skipped_adj = 0         # 共享顶点（正常拓扑，不是缺陷）
    skipped_aabb = 0        # AABB 不相交
    tested = 0              # 真做了精判
    _sev = {"TRANSVERSE": 0, "EDGE_PIERCE": 1, "COPLANAR_OVERLAP": 2, "CONTACT": 3}

    for (ix, iy, iz), members in buckets.items():
        m = len(members)
        if m < 2:
            continue
        for ii in range(m - 1):
            a = members[ii]
            for jj in range(ii + 1, m):
                b = members[jj]
                # 只在该对的最小共现桶处理（否则同一对会被多个桶各判一次）
                if ix != (kx[a] if kx[a] >= kx[b] else kx[b]):
                    continue
                if iy != (ky[a] if ky[a] >= ky[b] else ky[b]):
                    continue
                if iz != (kz[a] if kz[a] >= kz[b] else kz[b]):
                    continue
                total_cand += 1

                if not tset[a].isdisjoint(tset[b]):         # 邻接：共享顶点
                    skipped_adj += 1
                    continue
                if (amaxx[a] < aminx[b] - eps or amaxx[b] < aminx[a] - eps
                        or amaxy[a] < aminy[b] - eps or amaxy[b] < aminy[a] - eps
                        or amaxz[a] < aminz[b] - eps or amaxz[b] < aminz[a] - eps):
                    skipped_aabb += 1
                    continue
                if cap is not None and total_cand > cap:    # 预算：超了只数不再判
                    continue
                tested += 1

                pa, pb = tri_pts[a], tri_pts[b]
                kind, pos, ex = _pair_kind(pa, pb, eps)
                if kind is None:
                    # 共面重叠：法线平行 + 平面距离 < eps
                    na = np.cross(pa[1] - pa[0], pa[2] - pa[0])
                    nb = np.cross(pb[1] - pb[0], pb[2] - pb[0])
                    lna, lnb = np.linalg.norm(na), np.linalg.norm(nb)
                    if lna > 1e-30 and lnb > 1e-30:
                        cosang = abs(float(np.dot(na, nb)) / (lna * lnb))
                        dist = abs(float(np.dot(pb[0] - pa[0], na / lna)))
                        if cosang > 0.9999 and dist < eps:
                            drop = int(np.argmax(np.abs(na)))
                            a2 = _proj2d(pa, drop)
                            b2 = _proj2d(pb, drop)
                            if _tri2d_overlap(a2, b2, eps):
                                kind = "COPLANAR_OVERLAP"
                                pos = (pa.mean(0) + pb.mean(0)) / 2
                                # 「有没有重叠」不够：叠 1% 可以留，叠 90% 必须删。
                                # 比值分母取两者中较小的面积，=1 表示小面被整片覆盖。
                                ov = _clip2d_overlap_area(a2, b2)
                                aa, bb = _poly_area2d(a2), _poly_area2d(b2)
                                den = min(aa, bb)
                                ex = dict(overlap_measure=round(ov / den, 6) if den > 0 else None,
                                          plane_dist=round(float(dist), 10))
                if kind:
                    hits.append(dict(face_a=int(a), face_b=int(b), type=kind,
                                     position=[round(float(x), 6) for x in pos], **(ex or {})))

    unprocessed = total_cand - tested - skipped_adj - skipped_aabb
    overflow = unprocessed > 0

    # 风险分级：只加字段，不改 status。
    # 259 处穿模里 depth p50 只有对角线的 6e-5——不分级的话「259」会被当成
    # 「259 个必须重生成的缺陷」。分级让人能按深度分派，同时判定仍是二元的。
    for h in hits:
        if h.get("depth") is not None and diag > 0:
            rel = float(h["depth"]) / diag
            h["depth_rel"] = round(rel, 10)
            if h.get("pen_depth") is not None:
                h["pen_depth_rel"] = round(float(h["pen_depth"]) / diag, 10)
            if h.get("out_depth") is not None:
                h["out_depth_rel"] = round(float(h["out_depth"]) / diag, 10)
            if h["type"] in ("TRANSVERSE", "EDGE_PIERCE"):
                h["severity"] = ("SHALLOW_INTERSECTION" if rel < SHALLOW_DEPTH_REL
                                 else "SIGNIFICANT_INTERSECTION")
        elif h["type"] in ("TRANSVERSE", "EDGE_PIERCE"):
            h["severity"] = "UNCLASSIFIED"       # 没深度就没法分级，不许猜

    # 证据按严重度排序后再截断：最严重的必须在前，否则 max_report 会把真缺陷挡在报告外
    hits.sort(key=lambda h: (_sev[h["type"]], h["face_a"], h["face_b"]))

    trans = [h for h in hits if h["type"] == "TRANSVERSE"]
    pierce = [h for h in hits if h["type"] == "EDGE_PIERCE"]
    copl = [h for h in hits if h["type"] == "COPLANAR_OVERLAP"]
    cont = [h for h in hits if h["type"] == "CONTACT"]
    # 退化面单独成条：它们不参与精判，也不许冒充 CONTACT。
    # 一片零面积面是资产缺陷（通常是导出/焊接事故），但它不等于「两个面贴在一起」。
    degen_ev = []
    for i in sorted(dead)[:max_report]:
        p = tri_pts[i]
        degen_ev.append(dict(face_a=int(i), face_b=None, type="DEGENERATE_GEOMETRY",
                             position=[round(float(x), 6) for x in p.mean(0)],
                             reason=_degen_reason(p, eps)))
    # FAIL 只给「交线确实从两个三角形内部穿过」。
    # 重叠面 / 扎在边上 / 贴面接触都只算 WARN——它们通常是该焊该删，而不是模型卷了。
    # 2026-12-13 实测：90k 面 Tripo 直出件有 1392 处 EDGE_PIERCE 级别重叠，
    # 若一律 FAIL，这道闸会从「从不叫」变成「永远叫」，等于换一种假绿。
    status = "FAIL" if trans else ("WARN" if (pierce or copl or cont or n_bad) else "PASS")

    # 穿透深度分布：259 处这个数字本身不能决定要不要改模——
    # 0.03 单位的微穿（缝合误差）和 0.9 单位的深穿（模型卷了）处置完全不同。
    # 只报分布，不改判定；阈值要改是业务侧的决定。
    depths = sorted(float(h["line_len"]) / diag for h in trans if h.get("line_len") is not None) if diag > 0 else []
    pen_depths = sorted(float(h["depth"]) / diag for h in trans if h.get("depth") is not None) if diag > 0 else []
    # 真穿透（负侧）与外凸（正侧）分开汇总：depth 会把外凸算进「穿透深度」。
    pen_only = sorted(float(h["pen_depth"]) / diag for h in trans if h.get("pen_depth") is not None) if diag > 0 else []
    out_only = sorted(float(h["out_depth"]) / diag for h in trans if h.get("out_depth") is not None) if diag > 0 else []

    # 自检：**全量** hits 与退化项都必须证据完整（不只是被 max_report 截断的前 200 条）。
    # 这是「kind 与 evidence 必须来自同一条路径」的机器化检查。
    ev_problems = []
    for h in hits:
        pr = validate_finding(h)
        if pr:
            ev_problems.append(f"{h['type']} face_a={h['face_a']} face_b={h['face_b']}: {'; '.join(pr)}")
    for d in degen_ev:
        pr = validate_finding(d)
        if pr:
            ev_problems.append(f"DEGENERATE face_a={d['face_a']}: {'; '.join(pr)}")

    def _q(a, p):
        return round(a[min(len(a) - 1, int(p * (len(a) - 1)))], 8) if a else None

    report = dict(
        check="mesh_self_intersection",
        status=status,
        algorithm="SPATIAL_HASH_EDGE_TRIANGLE",
        triangles=int(n),
        degenerate_faces=n_bad,
        # ── 完整性指标：即使资源不足，也要能算出「扫了多少、还剩多少」──
        candidate_pairs_total=int(total_cand),
        candidate_pairs_tested=int(tested),
        skipped_adjacent_pairs=int(skipped_adj),
        skipped_aabb_pairs=int(skipped_aabb),
        unprocessed_pairs=int(unprocessed),
        unique_intersections=int(len(hits)),
        candidate_pairs=int(tested),
        candidate_overflow=bool(overflow),
        intersection_pairs=len(trans),
        edge_pierce_pairs=len(pierce),
        coplanar_pairs=len(copl),
        contact_pairs=len(cont),
        # 穿透深度（交线长 / 包围盒对角线）：p50 小 = 多为缝合级微穿
        depth_rel_p10=_q(depths, 0.10),
        depth_rel_p50=_q(depths, 0.50),
        depth_rel_p90=_q(depths, 0.90),
        depth_rel_max=_q(depths, 1.0),
        # 法向穿透深度（真深度）：与 line_len 是两个量，分开报
        penetration_depth_rel_p50=_q(pen_depths, 0.50),
        penetration_depth_rel_p90=_q(pen_depths, 0.90),
        penetration_depth_rel_max=_q(pen_depths, 1.0),
        # 有符号分量（2026-12-16）：pen=扎进对方体内（负侧），out=凸出到对方外侧（正侧）。
        # 历史 penetration_depth_rel_* 仍为 max(pen,out)，两者并排便于对照旧读数。
        pen_depth_rel_p50=_q(pen_only, 0.50),
        pen_depth_rel_p90=_q(pen_only, 0.90),
        pen_depth_rel_max=_q(pen_only, 1.0),
        out_depth_rel_max=_q(out_only, 1.0),
        eps=float(eps),
        eps_rel=eps_rel,
        diag=float(diag),
        cell=float(cell),
        evidence_defect_count=len(ev_problems),
        evidence_problems=ev_problems[:5],
        evidence=(degen_ev + hits)[:max_report],
        evidence_truncated=(len(degen_ev) + len(hits)) > max_report,
    )
    # 只对确有需要的内部调用给全量分档。不改默认 CLI 报告，也不在候选断档时补假统计。
    if depth_summary_spec is not None and status == "FAIL" and not overflow and report["evidence_truncated"]:
        report["depth_summary"] = summarize_depth(hits, **depth_summary_spec)
    if record_face_order and only is None and (hits or degen_ev) and not overflow and int(T.min()) >= 0:
        from paths_hash import bytes_digest
        report["triangle_order_sha256"] = bytes_digest(T.astype("<u4", copy=False).tobytes())
    return report


def check_parts(parts, *, eps_rel=DEFAULT_EPS_REL, max_report=100):
    """多件：件内自交与件间穿插**分开报**。

    `parts` = {件名: (verts, faces)}，vert/face 契约同 `check_mesh`。
    """
    selfs, inters = {}, []
    tris = {}
    for name, (v, f) in parts.items():
        r = check_mesh(v, f, eps_rel=eps_rel, max_report=max_report)
        selfs[name] = dict(status=r["status"], intersection_pairs=r["intersection_pairs"],
                           contact_pairs=r["contact_pairs"], triangles=r["triangles"],
                           evidence=r["evidence"][:5])
        V = _as_xyz(v)
        tris[name] = (V, triangulate(f))

    names = sorted(tris)
    for i, j in itertools.combinations(names, 2):
        (Va, Ta), (Vb, Tb) = tris[i], tris[j]
        hits = _cross_pair_test(Va, Ta, Vb, Tb, eps_rel=eps_rel, max_report=max_report)
        if hits["intersection_pairs"]:
            inters.append(dict(part_a=i, part_b=j, **hits))

    bad_self = [k for k, v in selfs.items() if v["status"] == "FAIL"]
    status = "FAIL" if (bad_self or inters) else "PASS"
    return dict(check="mesh_cross_part_intersection", status=status,
                parts=len(parts), self_intersection={k: v["status"] for k, v in selfs.items()},
                self_detail=selfs, inter_pairs=len(inters), inter=inters[:max_report])


def _cross_pair_test(Va, Ta, Vb, Tb, *, eps_rel, max_report):
    """两件之间的 AABB 粗筛 + 精判（件间不做邻接过滤：它们本来就不共享顶点）。"""
    allV = np.vstack([Va, Vb])
    diag = float(np.linalg.norm(allV.max(0) - allV.min(0)))
    eps = max(diag, 1e-12) * eps_rel
    pa, pb = Va[Ta], Vb[Tb]
    amin, amax = pa.min(1), pa.max(1)
    bmin, bmax = pb.min(1), pb.max(1)
    # O(n·m) 粗筛对白模多件偏慢，先按件 AABB 快速排除
    if np.any(amax.max(0) < bmin.min(0) - eps) or np.any(bmax.max(0) < amin.min(0) - eps):
        return dict(intersection_pairs=0, eps=eps, evidence=[])

    hits = []
    for i in range(len(pa)):
        m = np.all(bmax >= amin[i] - eps, axis=1) & np.all(bmin <= amax[i] + eps, axis=1)
        for j in np.nonzero(m)[0]:
            kind, pos, ex = _pair_kind(pa[i], pb[j], eps)
            if kind:
                hits.append(dict(face_a=int(i), face_b=int(j), type=kind,
                                 position=[round(float(x), 6) for x in pos], **(ex or {})))
                if len(hits) >= max_report:
                    return dict(intersection_pairs=len(hits), eps=eps,
                                evidence=hits, evidence_truncated=True)
    return dict(intersection_pairs=len(hits), eps=eps, evidence=hits, evidence_truncated=False)


def load(path):
    """按扩展名读件：OBJ 走 core.mesh_io，GLB 走 core.glbchunk；FBX 明确拒绝。"""
    ext = os.path.splitext(str(path))[1].lower()
    if ext == ".fbx":
        raise ValueError(f"[self_intersect] {path} 是 FBX，不能按 OBJ/GLB 文本读取。")
    if ext == ".glb":
        from core.glbchunk import mesh_cloud
        nv, (xs, ys, zs), faces = mesh_cloud(os.fspath(path), require_tri=True)
        return nv, (xs, ys, zs), [[a + 1, b + 1, c + 1] for a, b, c in faces]
    from core.mesh_io import load_obj_faces
    nv, coords, faces, _remap, _weld_nv = load_obj_faces(path)
    return nv, coords, faces


def check_file(path, *, eps_rel=DEFAULT_EPS_REL, max_candidates=MAX_CANDIDATES,
               max_report=200, depth_summary_spec=None, record_face_order=False):
    """单文件入口：返回单件自交报告（含文件路径与容差）。

    `max_candidates=None` 表示**不限**，全量精判。大件会慢（90k 面约 60s），
    但结果完整；默认值保留保险丝，报告里写明「未处理多少」。

    `max_report` 是**证据条数**上限（默认 200，按严重度排序后截断）。要统计分布
    就必须放开它——只取前 200 条数「集中在哪一段」，数到的其实是「最严重的 200 处
    在哪」，不是分布（2026-12-15 实测踩过：前 200 条 94% 落在同一高度带，全量只有 7.5%）。
    """
    from rigcheck_util import sha256_of
    if record_face_order:
        from core.mesh_io import mesh_source_snapshot, MESH_SNAPSHOT_VERSION
        with mesh_source_snapshot(path) as snapshot:
            src_sha = sha256_of(snapshot)
            nv, (xs, ys, zs), faces = load(snapshot)
    else:
        src_sha = sha256_of(path, short=16)
        nv, (xs, ys, zs), faces = load(path)
    same_source = record_face_order and bool(src_sha)
    r = check_mesh((xs, ys, zs), faces, eps_rel=eps_rel, max_candidates=max_candidates,
                   max_report=max_report, depth_summary_spec=depth_summary_spec,
                   record_face_order=bool(same_source))
    order_sha = r.pop("triangle_order_sha256", None)
    if order_sha and same_source:
        r["face_order"] = {"encoding": "u32le-v1", "source_sha256": src_sha,
                           "indices_sha256": order_sha, "source_snapshot": MESH_SNAPSHOT_VERSION}
    r["src_sha16"] = src_sha[:16] if src_sha else None
    r["file"] = str(path)
    return r


def main(argv):
    import json
    from pathlib import Path
    args = [a for a in argv[1:] if not a.startswith("--")]
    eps_rel = DEFAULT_EPS_REL
    max_cand = MAX_CANDIDATES
    max_report = 200
    for a in argv[1:]:
        if a.startswith("--eps-rel="):
            eps_rel = float(a.split("=", 1)[1])
        elif a.startswith("--max-candidates="):
            v = a.split("=", 1)[1]
            max_cand = None if v.lower() in ("0", "none", "inf", "all") else int(v)
        elif a.startswith("--max-report="):
            # 0/all 表示全量证据：分布统计必须用它，否则数到的是「最严重的前 N 处」
            v = a.split("=", 1)[1]
            max_report = 10 ** 9 if v.lower() in ("0", "none", "inf", "all") else int(v)
    if not args:
        print("用法：python3 tools/geometry/self_intersect.py <x.obj|x.glb> [--eps-rel=1e-6] "
              "[--max-candidates=N|0] [--max-report=N|0]")
        return 2
    r = check_file(args[0], eps_rel=eps_rel, max_candidates=max_cand, max_report=max_report)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["status"] in ("PASS", "WARN") else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
