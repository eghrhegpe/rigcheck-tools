"""穿透度量（G7 的算法核，probe 与闸门共用）。

为什么不用接缝：见 docs/1067 —— 拆件之后件与件之间留 1–2 mm 天然缝，没有共边，
"接缝被拉开"这个观测量不存在。改用穿透：

  rest 下 A 的顶点到 B 表面的有向距离 ≈ 0（贴合）；
  摆姿势后用同一三角形 + 重心坐标把材质点带过去，有向距离**变号** = 穿透。

分账是关键：好件也会有 skin/cloth 变号（裙摆扫另一条腿、袖壳互穿），
判别力全在 **hair**（好件 1 对 / 坏件 16–17 对）。
"""
import numpy as np
from mathutils import Vector, kdtree, bvhtree

from pose import pose_sweep as ps

SKIN_PREFIX_HAIR = ps.HAIR


def _world(o, co):
    mw = np.array(o.matrix_world, dtype=np.float32)
    return co @ mw[:3, :3].T + mw[:3, 3]


def _tris(o):
    out = []
    for poly in o.data.polygons:                 # 多边形混着三角/四边，一律扇形三角化
        vs = list(poly.vertices)
        for k in range(1, len(vs) - 1):
            out.append((vs[0], vs[k], vs[k + 1]))
    return np.array(out, dtype=np.int32) if out else np.zeros((0, 3), np.int32)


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
    BVH = {n: bvhtree.BVHTree.FromPolygons(
        [tuple(v) for v in R[n].tolist()], [tuple(int(x) for x in t) for t in T[n]], epsilon=0.0)
        for n in names}
    allp = np.vstack([R[n] for n in names])
    owner = np.concatenate([np.full(len(R[n]), i, dtype=np.int32) for i, n in enumerate(names)])
    START = np.concatenate([[0], np.cumsum([len(R[n]) for n in names])])[:-1].astype(np.int64)
    kd = kdtree.KDTree(len(allp))
    for i, p in enumerate(allp):
        kd.insert((float(p[0]), float(p[1]), float(p[2])), i)
    kd.balance()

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
        names = {g.index: g.name for g in m.vertex_groups}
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
    dom = _dominant(meshes)
    hb = {b.name for b in arm.data.bones if "hair" in b.name.lower()}
    return [n for n, b in dom.items() if ps.klass(n) == "hair" and b in hb]


def cells(arm, meshes, L, T, plan, stuck=None):
    """plan: [(骨名, x°, z°)]；返回每格的统计（含按件类分账）。

    stuck：{件名: 权重和<0.9 的 bool 数组}。用来把 hair 变号拆成
    **被拖动**（A 顶点有权重）与**卡在 rest**（A 顶点没权重）——后者是 G2 的洞
    在变形里的表现，不该让 G7 二次记账（芦花 2026-12-07 实测：hair 5 对全是卡住的）。
    """
    res = []
    for bone, ax, az in plan:
        if not ps._pose2(arm, bone, ax, az):
            continue
        cur = _cur(meshes)
        sd1 = L["SD"].copy()
        for i in range(len(L["A"])):
            an, bn = L["A"][i], L["B"][i]
            t = T[bn][L["BT"][i]]
            v0, v1, v2 = cur[bn][t[0]], cur[bn][t[1]], cur[bn][t[2]]
            n = np.cross(v1 - v0, v2 - v0)
            ln = np.linalg.norm(n)
            if ln < 1e-12:
                continue
            n /= ln
            q = L["BC"][i][0] * v0 + L["BC"][i][1] * v1 + L["BC"][i][2] * v2
            sd1[i] = float(np.dot(cur[an][L["AI"][i]] - q, n))
        flip = np.sign(sd1) != np.sign(L["SD"])
        depth = np.where(flip, np.abs(sd1) * 1000.0, 0.0)
        kl = np.array([ps.klass(n) for n in L["A"]])
        # 件名冒充头发（ADR §二十.32）：matsuri 的 `hair_long_R` 里装的是**脸/口腔内壳**
        # （主导骨 spine.006 / tongue / cheek.B.R），变号会把「脸颊自穿」记成头发撕裂。
        # 真头发件的判据改成**主导骨是头发骨**，不是名字前缀。
        if not hasattr(cells, "_dom"):
            dom = _dominant(meshes)
            hair_bones = {b.name for b in arm.data.bones if "hair" in b.name.lower()}
            cells._dom = (dom, hair_bones)
        dom, hair_bones = cells._dom
        for nm in set(L["A"].tolist()):
            if ps.klass(nm) == "hair" and dom.get(nm) not in hair_bones:
                kl[L["A"] == nm] = "skin"
        is_stuck = np.zeros(len(L["A"]), dtype=bool)
        if stuck:
            for nm, mask in stuck.items():
                sel = L["A"] == nm
                if sel.any():
                    is_stuck[sel] = mask[L["AI"][sel]]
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


def verdict(cell_rows, hair_max=3, n_links=None, n_hair_pieces=None):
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
            "total": total, "limit": hair_max, "cells": cells_doc, "worst": worst}
    if n_links == 0:
        return "SKIP", dict(base, reason="件间无贴合面（未拆件？），穿透无从测", cells={}, worst=None)
    if n_hair_pieces == 0:
        return "SKIP", dict(base, reason="无 hair 类件（无头发骨/无真头发件），判据无处落")
    # 判词用 hair 变号总数：实测「拖/卡」拆分**会漏报**——verU2 的坏头发正是
    # 「一半有权重一半没有」的剪切边界，flip 多发生在卡住的那半边，按「拖」判会漏
    # （2026-12-07 回测：verU2 hair 16 → 拖 2，判成 OK）。所以拆出来的两个数只作诊断，
    # 判词仍用总数；「卡住」的那部分属于 G2 的洞，两闸同时报不算重复记账，是同一个病的两面。
    return ("FAIL" if hair > hair_max else "OK"), {
        "hair": hair, "hair_dragged": dragged, "hair_stuck": n_stuck,
        "total": total, "limit": hair_max,
        "cells": {("%s|%+.0f|%+.0f" % (c["bone"], c["x"], c["z"])): c for c in cell_rows},
        "worst": worst}
