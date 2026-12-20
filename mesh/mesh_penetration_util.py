"""穿透度量（G7 的算法核，probe 与闸门共用）。

为什么不用接缝：见 docs/1067 —— 拆件之后件与件之间留 1–2 mm 天然缝，没有共边，
"接缝被拉开"这个观测量不存在。改用穿透：

  rest 下 A 的顶点到 B 表面的有向距离 ≈ 0（贴合）；
  摆姿势后用同一三角形 + 重心坐标把材质点带过去，有向距离**变号** = 穿透。

分账是关键：好件也会有 skin/cloth 变号（裙摆扫另一条腿、袖壳互穿），
判别力全在 **hair**（好件 1 对 / 坏件 16–17 对）。
"""
import os
import sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.weight import group_name_map  # noqa: E402
from core.geom import build_kdtree  # noqa: E402
try:
    from mathutils import Vector, kdtree, bvhtree
except ModuleNotFoundError:  # pure verdict tests, not the Blender evaluator
    Vector = kdtree = bvhtree = None

from core import pose_prims as ps

SKIN_PREFIX_HAIR = ps.HAIR


def _world(o, co):
    mw = np.array(o.matrix_world, dtype=np.float32)
    return co @ mw[:3, :3].T + mw[:3, 3]


def _tris(o):
    """多边形 → 三角索引；三角/四边走 foreach_get 向量化（与扇形三角化逐行同序）。"""
    me = o.data
    np_ = len(me.polygons)
    if np_ == 0:
        return np.zeros((0, 3), np.int32)
    lt = np.empty(np_, dtype=np.int32)
    me.polygons.foreach_get("loop_total", lt)
    if np.any(lt < 3):
        return np.zeros((0, 3), np.int32)
    if not np.all((lt == 3) | (lt == 4)):
        out = []                                 # 含五边以上：保留旧扇形兜底（罕见）
        for poly in me.polygons:
            vs = list(poly.vertices)
            for k in range(1, len(vs) - 1):
                out.append((vs[0], vs[k], vs[k + 1]))
        return np.array(out, dtype=np.int32) if out else np.zeros((0, 3), np.int32)
    ls = np.empty(np_, dtype=np.int32)
    me.polygons.foreach_get("loop_start", ls)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    lens = lt - 2
    starts = np.cumsum(lens) - lens
    out = np.empty((int(lens.sum()), 3), dtype=np.int32)
    is3 = lt == 3
    if np.any(is3):
        b = ls[is3]
        out[starts[is3]] = np.stack([lv[b], lv[b + 1], lv[b + 2]], axis=1)
    is4 = ~is3
    if np.any(is4):
        b = ls[is4]
        r = starts[is4]
        v0, v1, v2, v3 = lv[b], lv[b + 1], lv[b + 2], lv[b + 3]
        out[r] = np.stack([v0, v1, v2], axis=1)       # 与旧扇形 (0,1,2)
        out[r + 1] = np.stack([v0, v2, v3], axis=1)   # 与旧扇形 (0,2,3)
    return out


def rest_state(arm, meshes):
    """算 rest 顶点（世界）与三角面，必须先 ps._clear(arm)。"""
    ps._clear(arm)
    R, T = {}, {}
    for o in meshes:
        n = len(o.data.vertices)
        a = np.empty(n * 3, dtype=np.float32)
        o.data.vertices.foreach_get("co", a)
        R[o.name] = _world(o, a.reshape(n, 3))
        T[o.name] = _tris(o)
    return R, T


def build_links(R, T, near=0.0015):
    """rest 贴合点对：A 顶点 → (B 件名, 三角形号, 重心坐标, rest 有向距离)。"""
    names = [n for n in R if len(T[n])]
    # FromPolygons 直接收 Python list 序列；旧写法逐顶点 tuple + 逐三角 tuple(int) 生成
    # 19 万次生成器调用（莲 103 件 profile 0.35s），且不改变顶点/面顺序。
    BVH = {n: bvhtree.BVHTree.FromPolygons(
        R[n].tolist(), T[n].tolist(), epsilon=0.0)
        for n in names}
    allp = np.vstack([R[n] for n in names])
    owner = np.concatenate([np.full(len(R[n]), i, dtype=np.int32) for i, n in enumerate(names)])
    START = np.concatenate([[0], np.cumsum([len(R[n]) for n in names])])[:-1].astype(np.int64)
    kd = build_kdtree((float(p[0]), float(p[1]), float(p[2])) for p in allp)

    A, AI, B, BT, BC, SD = [], [], [], [], [], []
    for ai, an in enumerate(names):
        for gi in np.where(owner == ai)[0].tolist():
            p = allp[gi]
            best = None
            for _, gj, _d in kd.find_range((float(p[0]), float(p[1]), float(p[2])), near):
                bn = names[owner[gj]]
                if bn == an:
                    continue
                loc, nor, tri, _dist = BVH[bn].find_nearest(Vector(p.tolist()), near)
                if loc is None or tri is None:
                    continue
                sd = (Vector(p.tolist()) - loc).dot(nor)
                if abs(sd) > near or abs(sd) < 1e-6:
                    continue
                if best is None or abs(sd) < abs(best[3]):
                    best = (bn, tri, loc, sd)
            if best is None:
                continue
            bn, tri, loc, sd = best
            v0, v1, v2 = (Vector(R[bn][k].tolist()) for k in T[bn][tri])
            e1, e2, q = v1 - v0, v2 - v0, loc - v0
            d00, d01, d11 = e1.dot(e1), e1.dot(e2), e2.dot(e2)
            d20, d21 = q.dot(e1), q.dot(e2)
            den = d00 * d11 - d01 * d01
            if abs(den) < 1e-16:
                continue
            bv = (d11 * d20 - d01 * d21) / den
            bw = (d00 * d21 - d01 * d20) / den
            A.append(an); AI.append(int(gi - START[ai])); B.append(bn); BT.append(int(tri))
            BC.append((1.0 - bv - bw, bv, bw)); SD.append(float(sd))
    return {"A": np.array(A), "AI": np.array(AI, np.int32), "B": np.array(B),
            "BT": np.array(BT, np.int32), "BC": np.array(BC, np.float32).reshape(-1, 3),
            "SD": np.array(SD, np.float32)}


def _cur(meshes):
    dg = __import__("bpy").context.evaluated_depsgraph_get()
    out = {}
    for o in meshes:
        e = o.evaluated_get(dg)
        me = e.to_mesh()
        n = len(me.vertices)
        a = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", a)
        out[o.name] = _world(o, a.reshape(n, 3))
        e.to_mesh_clear()
    return out


def _dominant(meshes):
    """每件的**主导形变骨**（按权重总量取最大）。用于识别「件名冒充头发」的件。"""
    out = {}
    for m in meshes:
        names = group_name_map(m)
        tot = {}
        for v in m.data.vertices:
            for g in v.groups:
                n = names.get(g.group)
                if n:
                    tot[n] = tot.get(n, 0.0) + g.weight
        out[m.name] = max(tot, key=tot.get) if tot else ""
    return out


def hair_parts(arm, meshes):
    """真的头发件：件名像头发 **且** 主导骨是头发骨。

    为什么（ADR §二十.32）：matsuri 的 `hair_long_R` 主导骨是 `DEF-spine.001`（胸），
    整件是上衣侧片；按名字算 hair 会把「胸口/脸壳互穿」记成头发撕裂（4 对、5.98mm）。
    同理，资产根本没有头发骨时，G7 的 hair 判据无处落，应该 SKIP 而不是假 OK。
    """
    hb = {b.name for b in arm.data.bones if "hair" in b.name.lower()}
    if not hb:
        return []              # 无头发骨时判据无处落，不必遍历所有件顶点统计主导骨
    hair_objs = [m for m in meshes if ps.klass(m.name) == "hair"]
    if not hair_objs:
        return []
    dom = _dominant(hair_objs)
    return [n for n, b in dom.items() if ps.klass(n) == "hair" and b in hb]


def cells(arm, meshes, L, T, plan, stuck=None, *, hair_names=None):
    """plan: [(骨名, x°, z°)]；返回每格的统计（含按件类分账）。

    stuck：{件名: 权重和<0.9 的 bool 数组}。用来把 hair 变号拆成
    **被拖动**（A 顶点有权重）与**卡在 rest**（A 顶点没权重）——后者是 G2 的洞
    在变形里的表现，不该让 G7 二次记账（芦花 2026-12-07 实测：hair 5 对全是卡住的）。
    """
    res = []
    hair_names = set(hair_parts(arm, meshes) if hair_names is None else hair_names)
    kl = np.array([ps.klass(n) for n in L["A"]])
    # Keep the same directed-source accounting, but classify this scene only.
    # Caching on the function contaminated comparisons in a persistent process.
    for nm in set(L["A"].tolist()):
        if ps.klass(nm) == "hair" and nm not in hair_names:
            kl[L["A"] == nm] = "skin"
    # 预分组：每个姿态只做按件 gather + 批量叉积/点积，不再逐链接调 np.cross/np.dot。
    # 旧实现对每格 × 每链接（通常数千条）在 Python 里调 numpy，莲门禁 profile 中 cells 1.87s。
    m = len(L["A"])
    a_groups = []
    for nm in dict.fromkeys(L["A"].tolist()):
        sel = np.where(L["A"] == nm)[0]
        a_groups.append((nm, sel, L["AI"][sel].astype(np.int64)))
    b_groups = []
    for nm in dict.fromkeys(L["B"].tolist()):
        sel = np.where(L["B"] == nm)[0]
        tri = T[nm][L["BT"][sel].astype(np.int64)].astype(np.int64)
        b_groups.append((nm, sel, tri))
    bc_all = L["BC"].astype(np.float64)
    sd_old = L["SD"]
    is_stuck = np.zeros(m, dtype=bool)
    if stuck:
        for nm, mask in stuck.items():
            sel = L["A"] == nm
            if sel.any():
                is_stuck[sel] = mask[L["AI"][sel]]
    for bone, ax, az in plan:
        if not ps._pose2(arm, bone, ax, az):
            continue
        cur = _cur(meshes)
        sd1 = sd_old.copy()
        src = np.empty((m, 3), dtype=np.float64)
        for nm, sel, ai in a_groups:
            src[sel] = cur[nm][ai]
        for nm, sel, tri in b_groups:
            if not len(sel):
                continue
            vv = cur[nm][tri].astype(np.float64)          # (k, 3, 3)
            v0, v1, v2 = vv[:, 0], vv[:, 1], vv[:, 2]
            e1 = v1 - v0
            e2 = v2 - v0
            n = np.empty_like(e1)
            n[:, 0] = e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1]
            n[:, 1] = e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2]
            n[:, 2] = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
            ln = np.sqrt((n * n).sum(axis=1))
            ok = ln >= 1e-12
            if not ok.any():
                continue
            n = n / np.where(ok, ln, 1.0)[:, None]
            b = bc_all[sel]
            q = b[:, 0:1] * v0 + b[:, 1:2] * v1 + b[:, 2:3] * v2
            d = ((src[sel] - q) * n).sum(axis=1)
            d = np.where(ok, d, sd_old[sel].astype(np.float64))
            sd1[sel] = d.astype(sd_old.dtype)
        flip = np.sign(sd1) != np.sign(sd_old)
        depth = np.where(flip, np.abs(sd1) * 1000.0, 0.0)
        k = int(np.argmax(depth)) if len(depth) else 0
        res.append({"bone": bone, "x": ax, "z": az,
                    "flips": int(flip.sum()),
                    "by_klass": {c: int((flip & (kl == c)).sum()) for c in ("skin", "hair", "cloth")},
                    "hair_dragged": int((flip & (kl == "hair") & ~is_stuck).sum()),
                    "hair_stuck": int((flip & (kl == "hair") & is_stuck).sum()),
                    "max_mm": round(float(depth.max()), 2) if len(depth) else 0.0,
                    "over1mm": int((depth > 1.0).sum()),
                    "worst": [str(L["A"][k]), str(L["B"][k]), round(float(depth[k]), 2)]
                    if len(depth) else []})
    ps._clear(arm)
    return res


def verdict(cell_rows, hair_max=3, n_links=None, n_hair_pieces=None, n_hair_links=None):
    """hair 类变号对 > hair_max → FAIL；skin/cloth 只记账。

    前提不成立时返回 SKIP，**不是 OK**：单件/件间无贴合面（n_links=0）时没有可观测对象，
    没有 hair 类件时判据无处落。芦花 `luhua_sym_animated` 就是 1 件、贴合 0 对——
    这种情况打 OK 就是又一个假绿。
    """
    hair = sum(c["by_klass"].get("hair", 0) for c in cell_rows)
    dragged = sum(c.get("hair_dragged", 0) for c in cell_rows)
    n_stuck = sum(c.get("hair_stuck", 0) for c in cell_rows)
    total = sum(c["flips"] for c in cell_rows)
    worst = max((c for c in cell_rows), key=lambda c: c["max_mm"], default=None)
    cells_doc = {("%s|%+.0f|%+.0f" % (c["bone"], c["x"], c["z"])): c for c in cell_rows}
    # SKIP 也要把观测到的数量带出去（total/worst/cells），否则「没有可判对象」会连
    # 「实际有多少 self-intersection」一起吞掉（ADR §二十.32）。
    base = {"hair": hair, "hair_dragged": dragged, "hair_stuck": n_stuck,
            "total": total, "limit": hair_max, "cells": cells_doc, "worst": worst,
            "hair_links": n_hair_links}
    if n_links == 0:
        return "SKIP", dict(base, reason="件间无贴合面（未拆件？），穿透无从测", cells={}, worst=None)
    if n_hair_pieces == 0:
        return "SKIP", dict(base, reason="无 hair 类件（无头发骨/无真头发件），判据无处落")
    if not cell_rows:
        return "SKIP", dict(base, reason="没有成功执行的姿态探针")
    if n_hair_links == 0:
        return "SKIP", dict(base, reason="有 hair 类件，但没有以发件为起点的贴合探针")
    # 判词用 hair 变号总数：实测「拖/卡」拆分**会漏报**——verU2 的坏头发正是
    # 「一半有权重一半没有」的剪切边界，flip 多发生在卡住的那半边，按「拖」判会漏
    # （2026-12-07 回测：verU2 hair 16 → 拖 2，判成 OK）。所以拆出来的两个数只作诊断，
    # 判词仍用总数；「卡住」的那部分属于 G2 的洞，两闸同时报不算重复记账，是同一个病的两面。
    return ("FAIL" if hair > hair_max else "OK"), base
