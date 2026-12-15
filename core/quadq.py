"""四边面规则度与布线密度原语（纯 numpy，零 bpy）。

分工：
  `core/topo.py`  管「边怎么连」——非流形边、边界边、度数、连通壳。
  `core/quadq.py` 管「面规不规则」——四边形 scaled jacobian、长宽比、正交度、
                  角偏差、扭转、奇异点聚集、相邻面面积比。

几何口径对齐 quad-retopology 的 `retopo_core.quad_fields`（MIT），公式逐行照抄，
用于和上游读数交叉校验；`tests/test_quadq.py` 用解析解钉死（正方形 sj=1、菱形
aspect=2、凹四边形 sj<0）。

术语：
  sj        角点 scaled jacobian = (cross(e_next, e_prev)·Nf)/(|e_next||e_prev|)。
            正方形四角全 1；负值 = 凹角或翻转面，是硬伤。
  aspect    对边和之比 max(r, 1/r)，正方形 1，长条面 >1。
  ortho     两组对边中线的 |cos|，正方形 0，越接近 0 越正交。
  angle_dev 四角内角对 90° 的最大偏差（面级，不是逐角分位）。
  singular  内部 valence≠4 的顶点。**与上游不同的口径**：上游 `pole` 还要求
            「周围全是四边面」（`all_quads_around`），在三角/四边混合网格上
            会把几乎每个顶点判成极点（实测 546 个连片，失去意义）。
            这里只按度数判奇异，跨面型可比。
            （上游的严格口径要求「周围全是四边面」，在混合网格与开放网格上会
            把几乎全部顶点判成极点——实测 2,402/2,402，已丢弃不用。）
"""
from __future__ import annotations

import numpy as np

from core import topo as _topo


def _unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-30)


def quad_index(faces):
    """→ (idx, Q)：4 边面的面序号与该面的 4 个顶点 (q,4) int64。"""
    idx = [i for i, f in enumerate(faces) if len(f) == 4]
    if not idx:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 4), dtype=np.int64)
    return np.asarray(idx, dtype=np.int64), np.asarray([faces[i] for i in idx], dtype=np.int64)


def quad_fields(V, Q):
    """四边形质量字段。Q 为 (q,4) 顶点编号；V 为 (n,3) 坐标。角度单位：度。"""
    Q = np.asarray(Q, dtype=np.int64).reshape(-1, 4)
    if Q.size == 0:
        z = np.zeros(0)
        return {k: z for k in ("sj_min", "angle_dev", "angle_min", "angle_max",
                               "aspect", "ortho_cos", "warp", "area", "opp_edge_ratio")}
    P = np.asarray(V, dtype=float)[Q]
    nxt, prv = np.roll(P, -1, axis=1), np.roll(P, 1, axis=1)
    newell = np.cross(P, nxt).sum(axis=1)
    area = 0.5 * np.linalg.norm(newell, axis=1)
    Nf = _unit(newell)
    en, ep = nxt - P, prv - P
    ln = np.linalg.norm(en, axis=2)
    lp = np.linalg.norm(ep, axis=2)
    den = np.maximum(ln * lp, 1e-30)
    sj = (np.cross(en, ep) * Nf[:, None, :]).sum(2) / den
    ang = np.degrees(np.arccos(np.clip((en * ep).sum(2) / den, -1, 1)))
    L = np.linalg.norm(nxt - P, axis=2)                    # ab, bc, cd, da
    r = (L[:, 0] + L[:, 2]) / np.maximum(L[:, 1] + L[:, 3], 1e-30)
    aspect = np.maximum(r, 1.0 / np.maximum(r, 1e-30))
    a, b, c, d = P[:, 0], P[:, 1], P[:, 2], P[:, 3]
    u, v = 0.5 * ((b - a) + (c - d)), 0.5 * ((d - a) + (c - b))
    ortho = np.abs((u * v).sum(1)) / np.maximum(
        np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-30)
    n1, n2 = _unit(np.cross(b - a, c - a)), _unit(np.cross(c - a, d - a))
    n3, n4 = _unit(np.cross(c - b, d - b)), _unit(np.cross(d - b, a - b))
    w1 = np.degrees(np.arccos(np.clip((n1 * n2).sum(1), -1, 1)))
    w2 = np.degrees(np.arccos(np.clip((n3 * n4).sum(1), -1, 1)))
    warp = np.maximum(w1, w2)
    opp_ratio = np.maximum(
        np.maximum(L[:, 0], L[:, 2]) / np.maximum(np.minimum(L[:, 0], L[:, 2]), 1e-30),
        np.maximum(L[:, 1], L[:, 3]) / np.maximum(np.minimum(L[:, 1], L[:, 3]), 1e-30))
    return {"sj_min": sj.min(axis=1), "angle_dev": np.abs(ang - 90.0).max(axis=1),
            "angle_min": ang.min(axis=1), "angle_max": ang.max(axis=1),
            "aspect": aspect, "ortho_cos": ortho, "warp": warp, "area": area,
            "opp_edge_ratio": opp_ratio}


def warped_quad_mask(V, Q):
    """→ bool(q)：四边形投影后是否自交（扭面 / warped quad）。

    **术语更正（2026-12-15）**：本函数原名 `bowtie_mask`，与图论/网格修复文献里的
    «bowtie vertex» 撞名，但两者不是一件事——

      · 文献的 bowtie vertex = **非流形顶点**：两个面扇共用同一顶点、umbrella 断裂
        （见 Autodesk Alias《Mesh Repair》、mesh repairing 综述的 umbrella 定义）。
        拓扑性质，与几何无关，本函数判不了。
      · 本函数判的是**几何畸变**：把四边形投到自己的主平面上，两条对边是否相交。
        凸四边形永远不相交；自交说明这张「面」已经不是简单四边形（折叠/扭结）。

    真正的非流形顶点检测见 `core/topo.vertex_link_stats` + `nonmanifold_vertex.py`（L0-06）。
    `bowtie_mask` 作为兼容别名保留（读数 JSON 里的键 `quad.bowtie` 也照旧），
    但新代码、新文档、新结论一律用 `warped_quad` / `WARPED_QUAD`。


    判据必须用**边**相交（ab×cd 或 bc×da），不能用对角线：凸四边形的两条对角线
    本来就相交，用对角线判会把 99% 的正常面打成蝶形（踩过）。

    投影基取 PCA 前两个主轴（不能拿四边形自己的边 ab 当基——a、b 会被压到同一条
    轴上，导致整件误判）。

    与 warp 的关系（三件实测）：蝶形必然 warp>90（warp<90 的蝶形 = 0），
    但 warp>90 不必然是蝶形（丛雨 warp>90 有 196 个、蝶形只有 126 个）。
    所以 warp 是必要条件、不是充分条件；flipped 更弱，只覆盖蝶形的 37–52%。
    """
    if Q.size == 0:
        return np.zeros(0, dtype=bool)
    P = np.asarray(V, dtype=float)[Q]
    rel = P - P.mean(axis=1, keepdims=True)
    C = np.einsum("qki,qkj->qij", rel, rel)
    _, vec = np.linalg.eigh(C)                      # 升序；[:, :, 2] 最大
    u, v = vec[:, :, 2], vec[:, :, 1]
    x = (rel * u[:, None, :]).sum(axis=2)
    y = (rel * v[:, None, :]).sum(axis=2)
    pt = np.stack([x, y], axis=2)                   # (q,4,2)
    a, b, c, d = pt[:, 0], pt[:, 1], pt[:, 2], pt[:, 3]

    def cross2(o, p1, p2):
        return (p1[:, 0] - o[:, 0]) * (p2[:, 1] - o[:, 1]) - (p1[:, 1] - o[:, 1]) * (p2[:, 0] - o[:, 0])

    def seg_hit(p1, p2, p3, p4):
        return (cross2(p3, p4, p1) * cross2(p3, p4, p2) < 0) & \
               (cross2(p1, p2, p3) * cross2(p1, p2, p4) < 0)

    return seg_hit(a, b, c, d) | seg_hit(b, c, d, a)


# 兼容别名：老调用方（tests/test_quadq.py、旧读数脚本）不用改；新代码用 warped_quad_mask。
bowtie_mask = warped_quad_mask


def bowtie_stats(qf, bt, face_idx=None, V=None, Q=None):
    """蝶形的三个读数：个数、面积占比、>10mm² 的大面数。

    为什么不能只报个数：独角兽 88 个蝶形里 43 个 >10mm²，丛雨 126 个里只有 12 个——
    数量级差三倍，个数却看起来同量级。面积口径才是「要修几个面」。
    """
    area = qf["area"]
    tot = float(np.sum(area)) if area.size else 0.0
    pct = round(float(np.sum(area[bt])) / tot * 100, 3) if tot > 0 else None
    out = {"bowtie": int(bt.sum()), "bowtie_area_pct": pct,
           "bowtie_big": int((area[bt] * 1e6 > WARP_BIG_MM2).sum())}
    # 「针」与「洞」：面积 = 长 × 宽，一根 155mm 长、8mm 宽的针面积 1300mm²，
    # 视觉上只是一条细缝；同面积的 36×36 才是洞。用最短边/最长边区分。
    if Q is not None and V is not None:
        P = np.asarray(V, dtype=float)[Q]
        E = np.linalg.norm(np.roll(P, -1, axis=1) - P, axis=2)
        emin = E.min(axis=1)
        emax = np.maximum(E.max(axis=1), 1e-18)
        ratio = emin / emax
        out["bowtie_needle"] = int((bt & (ratio < WARP_NEEDLE_RATIO)).sum())
        if bt.any():
            _i = np.flatnonzero(bt)
            _emax = np.maximum(E[_i].max(axis=1), 1e-18)
            # 与 bowtie_items 同口径：min(最短边, 平均宽)，取更薄的那一个
            out["bowtie_widest"] = round(float(
                np.minimum(E[_i].min(axis=1), 2.0 * area[_i] / _emax).max() * 1000), 2)
        else:
            out["bowtie_widest"] = None
    else:
        out["bowtie_needle"] = None
        out["bowtie_widest"] = None
    # 热点面：面号 + 面积 + 质心（mm）。面号能贴回 blender 的 polygon index，
    # 质心能直接当拣选球心——没有坐标，面号在 2 万面里没法肉眼找。
    if V is not None and Q is not None and bt.any():
        idx = np.flatnonzero(bt)
        ctr = np.asarray(V, dtype=float)[Q[idx]].mean(axis=1) * 1000.0
        order = idx[np.argsort(-area[idx])][:10]
        pos = {int(i): j for j, i in enumerate(idx)}
        fi = face_idx if face_idx is not None else idx
        out["bowtie_hot"] = [{"face": int(fi[i]), "area_mm2": round(float(area[i] * 1e6), 3),
                              "c_mm": [round(float(v), 2) for v in ctr[pos[int(i)]]]}
                             for i in order]
    else:
        out["bowtie_hot"] = []
    return out


_ACTION = {"针": "删面重建", "折": "翻回或删重叠半", "条": "局部重试"}


def _kind_of(width_mm, short_edge_mm=None):
    """三类，按形状分。**「洞」这一类被删掉了**——25 个候选逐个渲出来，没有一个是洞。

    25 张实拍（render_holes/_sheet.png）全是「一片面折过去」：两个三角张开成 V，
    夹角接近平时的像单片三角，接近对折时像两片背靠背。没有一张中间缺一块、
    有边界环——那不是四边形自交能造出来的形状，缺面是碎片化（V≈3F）那一类问题。

    针：宽 < 3mm，贴图上一缝（1303mm² 那根 155mm 长的）
    折：宽 ≥ 10mm，一片面折过去了（原以为会在这档里找到洞，没找到）
    条：其余窄长带
    """
    if width_mm < REPAIR_NARROW_MM:
        return "针"
    if width_mm >= REPAIR_WIDE_MM:
        return "折"
    return "条"


def bowtie_items(V, Q, bt, area, face_idx=None):
    """全量蝶形面清单：面号、面积、宽度、质心、建议动作。**建议不是判据。**

    宽度 = min(最短边, 2*面积/最长边)——取两者里更薄的那个，因为单看任一个都会被反例骗：
      · 1303mm² 那根针：短边 1.2mm 诚实，但平均宽 16.75mm 会把它误判成「宽破面」；
      · 一个 10×10mm 被折成零面积的蝴蝶结：短边 10mm（四条边都 10mm），平均宽 0.07mm 才诚实。
    对 36×36 的洞两者都是 36，对 150×2 的条两者都是 2，所以取 min 不伤正常情况。
    按宽度分三档，因为面积分不出来：150×2 的针和 36×36 的洞面积可以一样，修法不同。
    """
    if not bt.any():
        return []
    P = np.asarray(V, dtype=float)[Q]
    E = np.linalg.norm(np.roll(P, -1, axis=1) - P, axis=2)
    emax = np.maximum(E.max(axis=1), 1e-18)
    emin = E.min(axis=1)
    # 宽度 = PCA 次轴（最薄方向）上的投影跨度。不能依赖 Newell 面积：
    # 对称 8 字蝶形的 Newell 面积恰好为 0（两半抵消），面积口径会把 36mm 的洞报成 0。
    rel = P - P.mean(axis=1, keepdims=True)
    C = np.einsum("qki,qkj->qij", rel, rel)
    _, vec = np.linalg.eigh(C)
    width = (np.abs((rel * vec[:, :, 1][:, None, :]).sum(axis=2)).max(axis=1)
             - np.min((rel * vec[:, :, 1][:, None, :]).sum(axis=2), axis=1))
    width = np.abs(width)
    idx = np.flatnonzero(bt)
    ctr = P[idx].mean(axis=1) * 1000.0
    out = []
    for j, i in enumerate(idx):
        w = width[i] * 1000.0
        out.append({
            "face": int(face_idx[i]) if face_idx is not None else int(i),
            "area_mm2": round(float(area[i] * 1e6), 2),
            "width_mm": round(float(w), 2),
            "short_edge_mm": round(float(emin[i] * 1000), 2),
            "avg_w_mm": round(float(2.0 * area[i] / emax[i] * 1000), 2),
            "len_mm": round(float(emax[i] * 1000), 2),
            "c_mm": [round(float(v), 1) for v in ctr[j]],
            "kind": _kind_of(w),
            "action": _ACTION[_kind_of(w)],
        })
    out.sort(key=lambda d: -d["width_mm"])
    return out


def vertex_stats(n, faces, edges):
    """→ dict(valence, n_faces, boundary, all_quads)：每个顶点的度数、面数、是否边界、周围是否全四边面。

    边界判据 `valence < 2*n_faces`：闭合扇里每个面贡献 2 条邻边（valence == 2*n_faces），
    开口扇缺一条（valence == 2*n_faces - 1）。非流形边会让 valence 更大，不会被误判成边界。
    """
    n = int(n)
    e = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    valence = _topo.valence(n, e)
    nfr = np.zeros(n, dtype=np.int64)
    allq = np.ones(n, dtype=bool)
    for poly in faces:
        q = len(poly) == 4
        for v in poly:
            nfr[v] += 1
            if not q:
                allq[v] = False
    boundary = valence < 2 * nfr
    return {"valence": valence, "n_faces": nfr, "boundary": boundary, "all_quads": allq}


def singular_clusters(n, edges, valence, boundary):
    """奇异点（内部 valence≠4）及经网格边连通的聚集。

    → dict(count, max_cluster, clusters_sorted[:10], boundary_count)
    三角为主的网格里 valence=6 遍地，count 会很大但 **max_cluster 才是信号**：
    一片连着的奇异点会让该区域弯曲无法预测，孤立的几个点本身无害。
    """
    n = int(n)
    m = (~boundary) & (valence != 4)
    e = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    sub = e[m[e[:, 0]] & m[e[:, 1]]] if len(e) else e.reshape(0, 2)
    uf = _topo.UnionFind(n)
    for a, b in sub:
        uf.union(int(a), int(b))
    sizes = {}
    for v in np.nonzero(m)[0]:
        sizes[uf.find(int(v))] = sizes.get(uf.find(int(v)), 0) + 1
    sz = sorted(sizes.values(), reverse=True)
    return {"count": int(m.sum()), "max_cluster": int(sz[0]) if sz else 0,
            "clusters": sz[:10], "boundary_count": int(boundary.sum())}


def area_ratio_p95(V, faces, edges):
    """相邻两面面积比 p95。比例 1 = 密度均匀；>2 说明面片大小突变。

    只用被恰好两个面共用的边（边界/非流形边不构成「相邻」）。
    """
    V = np.asarray(V, dtype=float)
    area = np.zeros(len(faces))
    for i, poly in enumerate(faces):
        P = V[list(poly)]
        area[i] = 0.5 * np.linalg.norm(np.cross(P, np.roll(P, -1, axis=0)).sum(axis=0))
    acc = {}
    for fi, poly in enumerate(faces):
        k = len(poly)
        for i in range(k):
            a, b = int(poly[i]), int(poly[(i + 1) % k])
            acc.setdefault((a, b) if a < b else (b, a), []).append(fi)
    rs = []
    for fl in acc.values():
        if len(fl) == 2:
            a1, a2 = area[fl[0]], area[fl[1]]
            if a1 > 0 and a2 > 0:
                rs.append(max(a1, a2) / min(a1, a2))
    if not rs:
        return None, 0
    return float(np.percentile(rs, 95)), len(rs)


def edges_from_faces(faces):
    """面表 → 唯一无向边 (N,2)。与 core.topo.face_edge_counts 同一套键。"""
    E, _ = _topo.face_edge_counts(faces)
    return E


# 翘曲分档：**读数口径，不是判据**。判据（要不要判死）只放在 rigcheck_util / topo_flow.evaluate。
WARP_WOBBLE_DEG = 30.0   # 一般翘曲：四边形已经不平面了
WARP_FOLD_DEG = 90.0     # 折叠：两个三角剖分法线反向，渲染时选哪条对角线都是错的
WARP_BIG_MM2 = 10.0      # 「看得见的大面」：绝对面积 > 10 mm²（模型单位按米，与 h_mm 同一假设）
WARP_NEEDLE_RATIO = 0.08 # 最短边/最长边 < 8% 判为「针」：不是洞，是细缝（实测针为 0.005）
REPAIR_NARROW_MM = 3.0   # 宽度 < 3mm：贴图上一缝，删面重建最省事（**建议档，不是判据**）
REPAIR_WIDE_MM = 10.0    # 宽度 > 10mm：够宽，算真破面，得看周围拓扑再重试


def warp_locate(V, Q, warp, face_idx, area=None):
    """把「哪个四边形翘得最狠」落到身体分段上。

    主轴取包围盒最长的那一维（Tripo 导出是 Y-up，即身高方向），归一化后切 10 带，
    带 0 在上、带 9 在下（相对主轴正向）。只回报有翘曲（>30°）的带——没翘的带不占篇幅。
    「30°」是读数口径不是门槛：三角化后四边形不再存在，所以这个量只在四边面化阶段有意义。
    """
    V = np.asarray(V, dtype=float)
    span = V.max(axis=0) - V.min(axis=0)
    axis = int(np.argmax(span))
    lo = float(V[:, axis].min())
    ctr = V[Q].mean(axis=1)
    rel = (ctr[:, axis] - lo) / max(float(span[axis]), 1e-9)
    band = np.clip((rel * 10).astype(np.int64), 0, 9)
    bands = []
    for b in range(10):
        m = band == b
        if not m.any():
            continue
        g30 = int((warp[m] > WARP_WOBBLE_DEG).sum())
        if g30 == 0:
            continue
        bands.append({"band": b, "quads": int(m.sum()), "gt30": g30,
                      "gt90": int((warp[m] > WARP_FOLD_DEG).sum()),
                      "warp_mean": round(float(warp[m].mean()), 1),
                      "warp_max": round(float(warp[m].max()), 1)})
    top = np.argsort(-warp)[:8]
    hot = [{"face": int(face_idx[i]), "warp": round(float(warp[i]), 1),
            "band": int(band[i])} for i in top]
    fold = warp > WARP_FOLD_DEG
    # 面数会骗人：折叠面中位面积只有普通面的 1/40，数出 196 个也只占 0.09% 表面积。
    # 所以同时报面积占比与「大面折叠数」，后者才是视觉/形变上够得着的量。
    pct = None
    big = None
    if area is not None and len(area) == len(warp) and float(np.sum(area)) > 0:
        pct = round(float(np.sum(area[fold])) / float(np.sum(area)) * 100, 3)
        big = int((area[fold] * 1e6 > WARP_BIG_MM2).sum())
    return {"warp_max": round(float(warp.max()), 1),
            "gt30": int((warp > WARP_WOBBLE_DEG).sum()),
            "gt90": int(fold.sum()), "bands": bands, "hot": hot,
            "fold_area_pct": pct, "fold_big": big}


def summarize(V, faces):
    """一次性给出布线质量汇总。纯函数，不读文件、不启 blender。"""
    V = np.asarray(V, dtype=float)
    n = len(V)
    nf = len(faces)
    arity = np.array([len(f) for f in faces], dtype=np.int64) if nf else np.zeros(0, dtype=np.int64)
    E = edges_from_faces(faces)
    L = _topo.edge_lengths(V, E) if len(E) else np.zeros(0)
    h = float(L.mean()) if L.size else 0.0
    cv = float(L.std() / h) if h > 0 else 0.0
    qi, Q = quad_index(faces)
    qf = quad_fields(V, Q)
    st = vertex_stats(n, faces, E)
    sing = singular_clusters(n, E, st["valence"], st["boundary"])
    bst = (bowtie_stats(qf, warped_quad_mask(V, Q), qi, V, Q) if qi.size
           else {"bowtie": 0, "bowtie_area_pct": None, "bowtie_big": None,
                 "bowtie_needle": None, "bowtie_widest": None, "bowtie_hot": []})
    arr95 = area_ratio_p95(V, faces, E)
    wl = warp_locate(V, Q, qf["warp"], qi, qf["area"]) if qi.size else None
    out = {
        "verts": n, "faces": nf, "h_mm": h * 1000,
        "edge_length_cv": cv,
        "faces_quad": int((arity == 4).sum()), "faces_tri": int((arity == 3).sum()),
        "faces_ngon": int((arity > 4).sum()),
        "quad_ratio": float((arity == 4).mean()) if nf else 0.0,
        "quad": {
            "count": int(qi.size),
            "sj_min": _r(_min(qf["sj_min"])),
            "sj_p05": _r(_pct(qf["sj_min"], 5)),
            "flipped": int((qf["sj_min"] < 0).sum()) if qi.size else 0,
            **bst,
            "aspect_p95": _r(_pct(qf["aspect"], 95)),
            "ortho_cos_p95": _r(_pct(qf["ortho_cos"], 95)),
            "angle_dev_p95": _r(_pct(qf["angle_dev"], 95)),
            "warp_p95": _r(_pct(qf["warp"], 95)),
            "opp_edge_ratio_p95": _r(_pct(qf["opp_edge_ratio"], 95)),
            **({"warp_max": wl["warp_max"], "warp_gt30": wl["gt30"], "warp_gt90": wl["gt90"],
                "warp_fold_area_pct": wl["fold_area_pct"], "warp_fold_big": wl["fold_big"],
                "warp_bands": wl["bands"], "warp_hot": wl["hot"]} if wl else
               {"warp_max": None, "warp_gt30": 0, "warp_gt90": 0,
                "warp_fold_area_pct": None, "warp_fold_big": None,
                "warp_bands": [], "warp_hot": []}),
        },
        "density": {"area_ratio_p95": _r(arr95[0]), "neighbor_pairs": arr95[1]},
        "singular": {"count": sing["count"], "max_cluster": sing["max_cluster"],
                     "top_clusters": sing["clusters"], "boundary_verts": sing["boundary_count"]},
    }
    return out


def _min(a):
    a = np.asarray(a, dtype=float)
    return float(a.min()) if a.size else None


def _pct(a, p):
    a = np.asarray(a, dtype=float)
    a = a[np.isfinite(a)]
    return float(np.percentile(a, p)) if a.size else None


def _r(x, nd=4):
    """数据层不截断精度：返回原值。格式化是调用方（CLI / 报告）的事，
    否则与上游逐位校验会被 round 到 4 位挡住。"""
    return None if x is None else float(x)
