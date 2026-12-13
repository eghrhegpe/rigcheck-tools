# -*- coding: utf-8 -*-
"""self_intersect.py — 通用网格自交检测（件内 self-intersection + 件间 interpenetration）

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

import numpy as np

CELL_FACTOR = 2.0          # 粗筛桶边长 = 中位边长 × 该系数
MAX_CANDIDATES = 400_000   # 超出即报 CANDIDATE_OVERFLOW（不静默截断）
DEFAULT_EPS_REL = 1e-6     # 容差 = 包围盒对角线 × 该系数
BARY_INSIDE = 0.01         # 交线落点距三角形边界的最小重心距离（低于此算「扎在边上」）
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
    """
    d = p2 - p1
    e1 = v1 - v0
    e2 = v2 - v0
    n1 = float(np.linalg.norm(e1))
    n2 = float(np.linalg.norm(e2))
    if n1 <= 0 or n2 <= 0:
        return None, 0.0, None
    h = np.cross(d, e2)
    det = np.dot(e1, h)
    # |det|/(n1·n2) = 两三角形相对姿态的尺度（长度量纲），与 eps_len 同量纲才可比
    if abs(det) / (n1 * n2) < eps_len:
        return None, 0.0, None
    inv = 1.0 / det
    svec = p1 - v0
    u = np.dot(svec, h) * inv
    if u < -tol_dim or u > 1 + tol_dim:
        return None, 0.0, None
    q = np.cross(svec, e1)
    v = np.dot(d, q) * inv
    if v < -tol_dim or u + v > 1 + tol_dim:
        return None, 0.0, None
    t = np.dot(e2, q) * inv
    if t < -tol_dim or t > 1 + tol_dim:
        return None, 0.0, None
    pt = p1 + t * d
    on_edge = (u <= tol_dim or v <= tol_dim or u + v >= 1 - tol_dim
               or t <= tol_dim or t >= 1 - tol_dim)
    return ("touch" if on_edge else "through"), float(t), pt


def _bary_min(pt, tri):
    """点到三角形的重心坐标最小值：≈0 表示落在边上，1/3 表示在正中心。"""
    v0, v1, v2 = tri
    n = np.cross(v1 - v0, v2 - v0)
    total = float(np.linalg.norm(n)) / 2
    if total <= 0:
        return 0.0
    parts = [float(np.linalg.norm(np.cross(v1 - pt, v2 - pt))) / 2,
             float(np.linalg.norm(np.cross(v2 - pt, v0 - pt))) / 2,
             float(np.linalg.norm(np.cross(v0 - pt, v1 - pt))) / 2]
    return min(parts) / total


def _pair_kind(pa, pb, eps):
    """一对不相邻三角形的关系判定。返回 (kind, pos)。

    关键（2026-12-13 实测）：同构立方体互相穿插时，交线会**恰好落在三角形剖分边上**，
    每条边-三角形命中都只报 `touch`。只看单次命中会把真实穿透判成接触。
    所以：收集双向全部命中点，/**两个命中点距离 > eps ⇒ 交线是线段 ⇒ 穿透**；
    只有一个点才是接触。
    """
    through_p, touch_p = None, []
    for tri_a, tri_b in ((pa, pb), (pb, pa)):
        for i in range(3):
            k, _t, pt = _seg_tri_hit(tri_a[i], tri_a[(i + 1) % 3],
                                     tri_b[0], tri_b[1], tri_b[2], eps)
            if k == "through":
                through_p = te_p = pt
                break
            if k == "touch":
                touch_p.append(pt)
        if through_p is not None:
            break
    if through_p is not None:
        # 与 touch→线段 那条路径同口径：只要落点深入**任一**三角形内部，就是真穿模；
        # 两者都贴边（重心都 ≈0）才是边-边/边-顶点级别的接触。
        bx = max(_bary_min(through_p, pa), _bary_min(through_p, pb))
        # via 必须写：这一档是「一条边穿过面」，本来就没有交线长度；
        # 报 line_len=0 而不标来源，会让人以为「没有交线」。
        ex = dict(bary=round(float(bx), 4), line_len=None, via="edge")
        return ("TRANSVERSE" if bx > BARY_INSIDE else "EDGE_PIERCE"), through_p, ex
    if len(touch_p) < 2:
        return ("CONTACT", touch_p[0], dict(bary=0.0, line_len=None, via="point")) if touch_p else (None, None, None)

    # 交线是线段。**还需证明两者各自跨越对方的平面**，否则只是贴着同一条线。
    # 反例（2026-12-13 实测）：竖直三角形的最低边贴在平面上，交线长 1.0，
    # 只看线段长度会把它判成穿透——它是面贴合，不是穿模。
    def _crosses(pa_, pb_):
        n = np.cross(pb_[1] - pb_[0], pb_[2] - pb_[0])
        ln = float(np.linalg.norm(n))
        if ln <= 0:
            return False
        d = (pa_ - pb_[0]) @ (n / ln)
        return bool(d.min() < -eps and d.max() > eps)

    if _crosses(pa, pb) and _crosses(pb, pa):
        far = max(itertools.combinations(range(len(touch_p)), 2),
                  key=lambda ij: float(np.linalg.norm(touch_p[ij[0]] - touch_p[ij[1]])))
        mid = (touch_p[far[0]] + touch_p[far[1]]) / 2
        # 交线必须**真的从两个三角形内部穿过**。仅落在边界（重心坐标 ≈0）时
        # 是「边扎进面」——Tripo 直出件里大量重叠薄片，这一档算 WARN 不算穿模。
        bxa = _bary_min(mid, pa)
        bxb = _bary_min(mid, pb)
        ll = float(np.linalg.norm(touch_p[far[0]] - touch_p[far[1]]))
        # 临界量必须进证据：「正好越过 0.01」与「整条边扎透」在报告里要能分开看，
        # 否则阈值一改，27 处穿模的来源就查不清了（不调阈值让自己好看，把分布摆出来）。
        ex = dict(bary=round(float(max(bxa, bxb)), 4), line_len=round(ll, 6), via="segment")
        return ("TRANSVERSE" if max(bxa, bxb) > BARY_INSIDE else "EDGE_PIERCE"), mid, ex
    return "CONTACT", touch_p[0], dict(bary=0.0, line_len=None, via="point")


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


# ── 单件/多件检测 ────────────────────────────────────────────────────────
def _as_xyz(verts):
    if isinstance(verts, tuple):                       # (xs, ys, zs) 契约
        xs, ys, zs = verts
        return np.column_stack([np.asarray(xs, float), np.asarray(ys, float), np.asarray(zs, float)])
    return np.asarray(verts, dtype=float)


def check_mesh(verts, faces, *, eps_rel=DEFAULT_EPS_REL, only=None, max_report=200):
    """单件自交。返回 dict（含证据与容差），不是布尔值。

    `only` 可给三角形子集（0-based 下标）只查这些——供探针与分块排查。
    """
    V = _as_xyz(verts)
    T = triangulate(faces)
    if only is not None:
        T = T[np.asarray(only, dtype=int)]
    n = len(T)
    if n < 2:
        return dict(check="mesh_self_intersection", status="PASS", triangles=int(n),
                    note="三角形不足两个，无从相交")

    lo = V.min(0)
    diag = float(np.linalg.norm(V.max(0) - lo))
    eps = max(diag, 1e-12) * eps_rel

    tri_pts = V[T]                                     # (n,3,3)
    aabb_min = tri_pts.min(1)
    aabb_max = tri_pts.max(1)

    # ── 粗筛：空间哈希 ──
    elen = np.linalg.norm(tri_pts[:, 0] - tri_pts[:, 1], axis=1)
    cell = float(np.median(elen)) * CELL_FACTOR
    cell = max(cell, diag * 1e-6) if diag > 0 else 1.0
    keys = np.floor(aabb_min / cell).astype(np.int64)
    keys2 = np.floor(aabb_max / cell).astype(np.int64)

    buckets: dict = {}
    for i in range(n):
        for ix in range(keys[i, 0], keys2[i, 0] + 1):
            for iy in range(keys[i, 1], keys2[i, 1] + 1):
                for iz in range(keys[i, 2], keys2[i, 2] + 1):
                    buckets.setdefault((ix, iy, iz), []).append(i)

    cand = set()
    for members in buckets.values():
        if len(members) < 2:
            continue
        for a, b in itertools.combinations(members, 2):
            cand.add((a, b) if a < b else (b, a))
    overflow = len(cand) > MAX_CANDIDATES
    if overflow:
        # 截断只为不把机器拖死；**如实报出来**，绝不假装查完了。
        cand = set(sorted(cand)[:MAX_CANDIDATES])

    hits = []
    for a, b in cand:
        ta, tb = T[a], T[b]
        if set(ta.tolist()) & set(tb.tolist()):
            continue                                   # 邻接：共享顶点，正常
        if np.any(aabb_max[a] < aabb_min[b] - eps) or np.any(aabb_max[b] < aabb_min[a] - eps):
            continue                                   # AABB 不相交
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
                    if _tri2d_overlap(_proj2d(pa, drop), _proj2d(pb, drop), eps):
                        kind = "COPLANAR_OVERLAP"
                        pos = (pa.mean(0) + pb.mean(0)) / 2
        if kind:
            hits.append(dict(face_a=int(a), face_b=int(b), type=kind,
                             position=[round(float(x), 6) for x in pos], **(ex or {})))

    # 证据按严重度排序后再截断：最严重的必须在前，否则 max_report 会把真缺陷挡在报告外
    _sev = {"TRANSVERSE": 0, "EDGE_PIERCE": 1, "COPLANAR_OVERLAP": 2, "CONTACT": 3}
    hits.sort(key=lambda h: (_sev[h["type"]], h["face_a"], h["face_b"]))

    trans = [h for h in hits if h["type"] == "TRANSVERSE"]
    pierce = [h for h in hits if h["type"] == "EDGE_PIERCE"]
    copl = [h for h in hits if h["type"] == "COPLANAR_OVERLAP"]
    cont = [h for h in hits if h["type"] == "CONTACT"]
    # FAIL 只给「交线确实从两个三角形内部穿过」。
    # 重叠面 / 扎在边上 / 贴面接触都只算 WARN——它们通常是该焊该删，而不是模型卷了。
    # 2026-12-13 实测：90k 面 Tripo 直出件有 1392 处 EDGE_PIERCE 级别重叠，
    # 若一律 FAIL，这道闸会从「从不叫」变成「永远叫」，等于换一种假绿。
    status = "FAIL" if trans else ("WARN" if (pierce or copl or cont) else "PASS")
    return dict(
        check="mesh_self_intersection",
        status=status,
        algorithm="SPATIAL_HASH_EDGE_TRIANGLE",
        triangles=int(n),
        candidate_pairs=int(len(cand)),
        candidate_overflow=bool(overflow),
        intersection_pairs=len(trans),
        edge_pierce_pairs=len(pierce),
        coplanar_pairs=len(copl),
        contact_pairs=len(cont),
        eps=float(eps),
        eps_rel=eps_rel,
        diag=float(diag),
        cell=float(cell),
        evidence=hits[:max_report],
        evidence_truncated=len(hits) > max_report,
    )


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
    """按扩展名读件（复用 part_peek.load_mesh 的唯一实现，不另开一套读取）。"""
    from part.part_peek import load_mesh
    return load_mesh(path)


def check_file(path, *, eps_rel=DEFAULT_EPS_REL):
    """单文件入口：返回单件自交报告（含文件路径与容差）。"""
    nv, (xs, ys, zs), faces = load(path)
    r = check_mesh((xs, ys, zs), faces, eps_rel=eps_rel)
    r["file"] = str(path)
    return r


def main(argv):
    import json
    from pathlib import Path
    args = [a for a in argv[1:] if not a.startswith("--")]
    eps_rel = DEFAULT_EPS_REL
    for a in argv[1:]:
        if a.startswith("--eps-rel="):
            eps_rel = float(a.split("=", 1)[1])
    if not args:
        print("用法：python3 self_intersect.py <x.obj|x.glb> [--eps-rel=1e-6]")
        return 2
    r = check_file(args[0], eps_rel=eps_rel)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["status"] in ("PASS", "WARN") else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
