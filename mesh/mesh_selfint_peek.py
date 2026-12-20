r"""mesh_selfint_peek.py — rest 姿态的面-面自交检查（有效性四条件里我们唯一没查的那条）

    python _rigcheck\mesh\mesh_selfint_peek.py x.obj|x.glb [--json 读数.json] [--top 8] [--max-pairs 4000] [--legacy]

默认走批量路径（NumPy，2026-12-08 实测 49,757 三角件 43s → 2.7s，16×）；
--legacy 逐对原实现，只用于对拍/回退。两份读数都带 `solver` 字段，事后能分清谁算的。

为什么要有它：网格有效性四条件（edge-manifold / vertex-manifold / **intersection-free** /
orientable，见 docs/709 引的综述线）里，前三条 `part_peek` 已落读数（`nonmanifold_edges` /
`nm_verts` / `flip_edges`），**自交一条从没查过**。而 `docs/712` §落地五 实测「99.0% 的蝴蝶结
是同一片布对自己折」——布贴布是这批 AI 网格的常态，自交命中几乎是必然。

判据刻意取**严格穿透**（transversal crossing），不是「有公共点」：
  A 的某条边与 B 的三角形内部相交，交点参数避开两端与三边（eps 内不认），
  且该边两端在 B 所在平面的**异侧**。
这样：共边/共顶点的相邻面对天然不计；只贴不穿的（含共面重叠、零厚壳贴合）**不计**——
那是 `nm_verts` / 重合顶点的地盘，混进来会把每个接缝都报成自交。
共面真重叠目前测不出，记在局限里。

件归属复用 `part_peek.analyze(vertex_maps=True)` 的焊后连通块（同一口径，别在这再挑一次网格）：
  same = 相交两面同属一个焊后件（布自己穿自己）
  cross = 分属两个件（两件互相插过去 → 渲染穿插 + 绑骨必打架）
只读数，不进 suspect、不改 asset.json。

批量普查的落盘规矩（docs/719 §全量普查）：逐件读数进 `reports/part/<资产>/<件名>_selfint.json`；
**跨资产汇总件只能进 `reports/legacy/`**——`reports/` 根级已冻结（toollint 规则 14，docs/218），别写根级。
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from tools.part.part_peek import analyze, load_mesh  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, repo_rel  # noqa: E402

ensure_utf8_stdio()  # 直跑件打印 ✓⚠→，GBK 控制台下不兜底会静默崩（toollint/stdio-guard）

EPS = 1e-9
# 交点离三角形边的最小相对距离（占三角形面积的比例）：低于它算「贴着边走」，不算穿透。
EDGE_MARGIN = 1e-4
AUDIT_MAX = 0        # >0 时附带前 N 对穿透的坐标明细（人工复核用）
# 每三角形候选对上限：纯防御（大三角 AABB 覆盖全场时是 O(n²) 内存）。
# R38-F44：撞上限的那部分候选原先**静默丢弃**，而密集穿插区恰好是第一个被丢的
# （大三角 AABB 与几千个小三角重叠 → 它自己的候选先被截）。现在撞限即进读数。
MAX_PAIRS_PER_TRI = 4000
# 批量路径的候选对分块：1.49M 面的 独角兽_幸福乐章 会把逐对数组撑到几百 MB，
# 按块处理让峰值内存与件规模脱钩（每块 20 万对 ≈ 40MB 中间量）。
CHUNK_PAIRS = 200_000
# 穿透深度数值下限：低于 1e-9 mm 的"命中"是退化薄片三角形的浮点噪声
# （实测 丛雨-和服1 有 3 对 depth=8.8e-15mm、ang=2e-13°，引擎里等于没有）。
# 两条路径共用同一判据，否则批量版会比逐对版少这几对、看起来像回归。
DEPTH_FLOOR_MM = 1e-9
# 扫描侧分块：1.49M 面件的候选对可到千万级，整表堆在内存会 OOM（7GB 机器，实测 2026-12-08）。
# 按三角形块产出候选对，块内先过滤/判定再丢，峰值内存与件规模脱钩。
SWEEP_CHUNK_TRIS = 40_000
CANDIDATE_NOTICE_PAIRS = 20_000_000


def triangulate(faces):
    """多边形面 → 三角形（扇形拆分，与 part_peek/obj_three 同法）。"""
    tris = []
    for idx in faces:
        for k in range(1, len(idx) - 1):
            tris.append((idx[0], idx[k], idx[k + 1]))
    return np.array(tris, dtype=np.int64)


def tri_aabb(co, tris):
    p = co[tris - 1]                      # (F,3,3)
    return p.min(axis=1), p.max(axis=1)


def sweep_pairs(lo, hi, max_pairs_per_tri=MAX_PAIRS_PER_TRI):
    """按 x 轴排序扫描出 AABB 可能重叠的面对（含共享顶点，后面再滤）。

    返回 `(pairs, truncated)`：`truncated` 是撞到 `max_pairs_per_tri` 上限的三角形个数。
    >0 表示这些三角形的后续候选**没进 pairs**，下游 selfint_pairs / same_part / cross_part /
    rate_per_1k_tris / depth_max_mm 一律是低估（R38-F44：原实现静默丢弃，读数看起来
    「只有 0 对自交」而真相是「多到数不完」）。调用方必须把该标记带进报告。
    """
    order = np.argsort(lo[:, 0], kind="stable")
    lo, hi = lo[order], hi[order]
    pairs = []
    n = len(lo)
    truncated = 0
    j = 1
    for i in range(n):
        # 前进窗口：hi[i] 之后没有候选
        j = max(j, i + 1)
        k = i + 1
        cnt = 0
        while k < n and lo[k, 0] <= hi[i, 0]:
            if (lo[k, 1] <= hi[i, 1] and lo[i, 1] <= hi[k, 1]
                    and lo[k, 2] <= hi[i, 2] and lo[i, 2] <= hi[k, 2]):
                pairs.append((int(order[i]), int(order[k])))
                cnt += 1
                if cnt >= max_pairs_per_tri:
                    # 撞限：窗口里剩下的 k 不再进 pairs。不逐个数了（那正是要防的 O(n²)），
                    # 只记「这个三角形的候选被截过」。
                    if k + 1 < n and lo[k + 1, 0] <= hi[i, 0]:
                        truncated += 1
                    break
            k += 1
    return (np.array(pairs, dtype=np.int64) if pairs
            else np.zeros((0, 2), dtype=np.int64)), truncated


def sweep_pairs_fast(lo, hi, max_pairs_per_tri=MAX_PAIRS_PER_TRI):
    """`sweep_pairs` 的向量化版：同一判据（x 轴扫描 + y/z AABB 包含），逐 i 用 NumPy 掩码取窗口。

    2026-12-08 实测（丛雨-和服1，49,757 三角、537,589 对）：24.4s → 1.36s（17.9×），
    候选对集合与逐对版**完全一致**、截断计数一致。逐对版留着做 `--legacy` 对拍。
    """
    order = np.argsort(lo[:, 0], kind="stable")
    lo, hi = lo[order], hi[order]
    n = len(lo)
    xlo = lo[:, 0]
    ends = np.searchsorted(xlo, hi[:, 0], side="right")   # 每个 i 的窗口右界（lo 已按 x 排序）
    out_i, out_k = [], []
    truncated = 0
    total = 0
    for i in range(n):
        k0 = i + 1
        end = int(ends[i])
        if end <= k0:
            continue
        cand = np.arange(k0, end, dtype=np.int64)
        ok = ((lo[cand, 1] <= hi[i, 1]) & (lo[i, 1] <= hi[cand, 1])
              & (lo[cand, 2] <= hi[i, 2]) & (lo[i, 2] <= hi[cand, 2]))
        idx = cand[ok]
        if not len(idx):
            continue
        if len(idx) > max_pairs_per_tri:
            # 与原版同一语义：这个三角形的候选被截过 → 记一次，读数必须跟 truncated 一起读
            truncated += 1
            idx = idx[:max_pairs_per_tri]
        total += len(idx)
        out_i.append(np.full(len(idx), order[i], dtype=np.int64))
        out_k.append(order[idx])
    if not out_i:
        return np.zeros((0, 2), dtype=np.int64), truncated
    return np.stack([np.concatenate(out_i), np.concatenate(out_k)], axis=1), truncated


def iter_sweep_fast(lo, hi, max_pairs_per_tri=MAX_PAIRS_PER_TRI, chunk_tris=SWEEP_CHUNK_TRIS):
    """`sweep_pairs_fast` 的分块版：同一判据、同一截断语义，每 `chunk_tris` 个三角形 yield 一批对。

    存在的理由只有一个：1.49M 面的件候选对到千万级，整表 np.stack 会顶爆 7GB 机器。
    总量不设闸——**内存靠分块控住，不靠少算**；候选对总量照实填进报告。
    """
    order = np.argsort(lo[:, 0], kind="stable")
    lo, hi = lo[order], hi[order]
    n = len(lo)
    xlo = lo[:, 0]
    ends = np.searchsorted(xlo, hi[:, 0], side="right")
    out_i, out_k = [], []
    truncated = 0
    for i in range(n):
        k0 = i + 1
        end = int(ends[i])
        if end <= k0:
            continue
        cand = np.arange(k0, end, dtype=np.int64)
        ok = ((lo[cand, 1] <= hi[i, 1]) & (lo[i, 1] <= hi[cand, 1])
              & (lo[cand, 2] <= hi[i, 2]) & (lo[i, 2] <= hi[cand, 2]))
        idx = cand[ok]
        if not len(idx):
            continue
        if len(idx) > max_pairs_per_tri:
            truncated += 1
            idx = idx[:max_pairs_per_tri]
        out_i.append(np.full(len(idx), order[i], dtype=np.int64))
        out_k.append(order[idx])
        if (i + 1) % chunk_tris == 0:
            yield (np.stack([np.concatenate(out_i), np.concatenate(out_k)], axis=1)
                   if out_i else np.zeros((0, 2), dtype=np.int64)), truncated
            out_i, out_k, truncated = [], [], 0
    # 收尾必须无条件吐一次：`continue` 会跳过块内 flush，小件全靠这里出数据
    yield (np.stack([np.concatenate(out_i), np.concatenate(out_k)], axis=1)
           if out_i else np.zeros((0, 2), dtype=np.int64)), truncated


def _shared_mask(tris, pairs, chunk=CHUNK_PAIRS):
    """向量化替换 `[shared_vertices(tris,i,j) for i,j in pairs]`：True = 两三角共顶点。

    pairs 存的是 tris 的下标（不是顶点号）；共顶点对是相邻面，天然不算穿透。
    """
    out = np.zeros(len(pairs), dtype=bool)
    for s in range(0, len(pairs), chunk):
        q = pairs[s:s + chunk]
        a = tris[q[:, 0]]                 # (m,3) 顶点号
        b = tris[q[:, 1]]
        out[s:s + len(q)] = (a[:, :, None] == b[:, None, :]).any(axis=(1, 2))
    return out


def _hit_chunk(co, tris, pairs, margin):
    """批量 `strict_hit`（一块候选对）：返回 (mask, 角, 深度)。

    语义与逐对版对齐：先试 (i,j) 再试 (j,i)，任一向命中即算；角/深度取该向 3 条边里**最深**的那条。
    差异只在浮点：原版逐对算，退化薄片会掉出 1e-15mm 的"命中"，这里被 DEPTH_FLOOR_MM 滤掉。
    """
    M = len(pairs)
    ang = np.zeros(M)
    dep = np.zeros(M)
    hit = np.zeros(M, dtype=bool)

    def one_dir(idx_a, idx_b):
        Ta = co[tris[idx_a] - 1]          # (M,3,3)
        Tb = co[tris[idx_b] - 1]
        nrm = np.cross(Tb[:, 1] - Tb[:, 0], Tb[:, 2] - Tb[:, 0])
        nn = np.linalg.norm(nrm, axis=1)
        valid = nn > 1e-18
        best_ang = np.zeros(M)
        best_dep = np.zeros(M)
        ok_any = np.zeros(M, dtype=bool)
        for e in range(3):
            p = Ta[:, e, :]
            q = Ta[:, (e + 1) % 3, :]
            d0 = np.einsum("ij,ij->i", nrm, p - Tb[:, 0])
            d1 = np.einsum("ij,ij->i", nrm, q - Tb[:, 0])
            cross = (d0 * d1 < 0) & valid
            tsafe = np.where(cross, d0 / np.where(cross, d0 - d1, 1.0), 0.0)
            cross &= (tsafe > 1e-7) & (tsafe < 1.0 - 1e-7)
            if not cross.any():
                continue
            pt = p + tsafe[:, None] * (q - p)
            k = np.argmax(np.abs(nrm), axis=1)
            inside = np.zeros(M, dtype=bool)
            for kk in (0, 1, 2):
                sel = (k == kk) & cross
                if not sel.any():
                    continue
                ax = [0, 1, 2]
                ax.remove(kk)
                a_, b_ = ax
                A, B, C = Tb[sel, 0], Tb[sel, 1], Tb[sel, 2]
                P = pt[sel]
                area = ((A[:, a_] - C[:, a_]) * (B[:, b_] - C[:, b_])
                        - (B[:, a_] - C[:, a_]) * (A[:, b_] - C[:, b_]))
                absarea = np.abs(area)
                good = absarea > 1e-18
                sgn = np.where(area > 0, 1.0, -1.0)
                ds = []
                for i0 in range(3):
                    Q = Tb[sel, i0]                     # cr(pt, tri[i], tri[i+1])：q=tri[i], r=tri[i+1]
                    R = Tb[sel, (i0 + 1) % 3]
                    ds.append(sgn * ((P[:, a_] - R[:, a_]) * (Q[:, b_] - R[:, b_])
                                     - (Q[:, a_] - R[:, a_]) * (P[:, b_] - R[:, b_])))
                mind = np.minimum(np.minimum(ds[0], ds[1]), ds[2])
                good &= (mind > 0) & (mind / np.where(good, absarea, 1.0) >= margin)
                inside[sel] = good
            use = cross & inside
            if not use.any():
                continue
            el = np.linalg.norm(q - p, axis=1)
            denom = np.where((el > 0) & (nn > 0), nn * el, 1.0)
            ang_e = np.degrees(np.arcsin(np.minimum(1.0, np.abs(d0 - d1) / denom)))
            dep_e = np.maximum(np.abs(d0), np.abs(d1)) / np.where(nn > 0, nn, 1.0) * 1000.0
            upd = use & (~ok_any | (dep_e > best_dep))
            best_ang = np.where(upd, ang_e, best_ang)
            best_dep = np.where(upd, dep_e, best_dep)
            ok_any |= use
        return ok_any, best_ang, best_dep

    ok1, a1, d1_ = one_dir(pairs[:, 0], pairs[:, 1])
    ok2, a2, d2_ = one_dir(pairs[:, 1], pairs[:, 0])
    hit = ok1 | ok2
    ang = np.where(ok1, a1, a2)
    dep = np.where(ok1, d1_, d2_)
    hit &= dep >= DEPTH_FLOOR_MM          # 与逐对版同一深度下限
    return hit, ang, dep


def hits_batch(co, tris, pairs, margin, chunk=CHUNK_PAIRS):
    """按块跑 `_hit_chunk`，峰值内存与件规模脱钩。"""
    hit = np.zeros(len(pairs), dtype=bool)
    ang = np.zeros(len(pairs))
    dep = np.zeros(len(pairs))
    for s in range(0, len(pairs), chunk):
        q = pairs[s:s + chunk]
        h, a, d = _hit_chunk(co, tris, q, margin)
        hit[s:s + len(q)] = h
        ang[s:s + len(q)] = a
        dep[s:s + len(q)] = d
    return hit, ang, dep


def _inside_2d(pt, tri, nrm, margin):
    """点已在三角形所在平面上 → 投影到主轴缺失的 2D，同侧法判严格内部（离边 ≥ margin 比例）。"""
    k = int(np.argmax(np.abs(nrm)))
    ax = [0, 1, 2]
    ax.remove(k)
    a, b = ax

    def cr(p, q, r):
        return (p[a] - r[a]) * (q[b] - r[b]) - (q[a] - r[a]) * (p[b] - r[b])

    area = cr(tri[0], tri[1], tri[2])
    if abs(area) <= 1e-18:
        return False
    sgn = 1.0 if area > 0 else -1.0
    d = [sgn * cr(pt, tri[i], tri[(i + 1) % 3]) for i in range(3)]
    if min(d) <= 0:
        return False
    return min(d) / abs(area) >= margin


def strict_hit(co, tris, i, j, margin):
    """三角形 i 有边严格穿过三角形 j 时，返回 (穿透角°, 最大穿出深度mm)；否则 None。

    「只贴不穿」不算自交：共面贴合、顶点相接、边搭边都归 `nm_verts` / 重合顶点，不在这报。
    深度按未归一化法线折算成米再转 mm——它才是「引擎里看得见多少」的量纲，
    芳乃实测：命中里既有 0.06mm 的擦过，也有 268mm 的整片插过去（docs/719）。
    """
    Ti = co[tris[i] - 1]
    Tj = co[tris[j] - 1]
    nrm = np.cross(Tj[1] - Tj[0], Tj[2] - Tj[0])
    nn = float(np.linalg.norm(nrm))
    if nn <= 1e-18:
        return None                        # 退化三角形
    best = None
    for e in range(3):
        p, q = Ti[e], Ti[(e + 1) % 3]
        d0 = float(np.dot(nrm, p - Tj[0]))
        d1 = float(np.dot(nrm, q - Tj[0]))
        if d0 * d1 >= 0.0:
            continue                       # 同侧或整条边在面上
        t = d0 / (d0 - d1)
        if t <= 1e-7 or t >= 1.0 - 1e-7:
            continue                       # 交点落在边的端点 → 是相接不是穿透
        if not _inside_2d(p + t * (q - p), Tj, nrm, margin):
            continue
        el = float(np.linalg.norm(q - p))
        ang = float(np.degrees(np.arcsin(min(1.0, abs(d0 - d1) / (nn * el))))) if el > 0 else 0.0
        depth = max(abs(d0), abs(d1)) / nn * 1000.0
        if best is None or depth > best[1]:
            best = (ang, depth)
    if best is not None and best[1] < DEPTH_FLOOR_MM:
        return None                 # 浮点噪声，不是穿透（与批量路径同一判据）
    return best


def shared_vertices(tris, i, j):
    return len(set(int(x) for x in tris[i]) & set(int(x) for x in tris[j]))


def run(path, top=8, margin=EDGE_MARGIN, audit=0, max_pairs=MAX_PAIRS_PER_TRI,
        fast=True):
    t0 = time.time()
    res = analyze(path, vertex_maps=True)
    if "error" in res:
        return res
    nv, (xs, ys, zs), faces = load_mesh(path)
    co = np.stack([xs, ys, zs], axis=1)
    tris = triangulate(faces)
    comp = np.asarray(res["vertex_comp"], dtype=np.int64)   # 每原始顶点 → 焊后件下标
    tri_comp = comp[tris[:, 0] - 1]

    span = co.max(axis=0) - co.min(axis=0)
    lo, hi = tri_aabb(co, tris)
    if fast:
        # 批量路径：三段各自向量化（扫描 / 共顶点过滤 / 穿透判定），语义与 --legacy 对齐
        hits, trunc_tris, n_cand = [], 0, 0
        for pairs, trunc in iter_sweep_fast(lo, hi, max_pairs):
            trunc_tris += trunc
            n_cand += len(pairs)
            if not len(pairs):
                continue
            pairs = pairs[~_shared_mask(tris, pairs)]
            if not len(pairs):
                continue
            hit, h_ang, h_dep = hits_batch(co, tris, pairs, margin)
            hits.extend((int(i), int(j), int(tri_comp[i]), int(tri_comp[j]), float(a), float(d))
                        for (i, j), h, a, d in zip(pairs, hit, h_ang, h_dep) if h)
        if n_cand > CANDIDATE_NOTICE_PAIRS:
            print(f"[selfint] 候选对 {n_cand:,}（> {CANDIDATE_NOTICE_PAIRS:,}）："
                  f"已按 {SWEEP_CHUNK_TRIS:,} 三角/块流过，读数不受影响，只是慢", flush=True)
        solver = "batch"
    else:
        pairs, trunc_tris = sweep_pairs(lo, hi, max_pairs)
        # 滤掉共顶点的相邻面对（含只贴一点的）
        if len(pairs):
            sv = np.array([shared_vertices(tris, i, j) for i, j in pairs], dtype=np.int8)
            pairs = pairs[sv == 0]
        hits = []
        for i, j in pairs:
            m = strict_hit(co, tris, int(i), int(j), margin) or strict_hit(co, tris, int(j), int(i), margin)
            if m:
                hits.append((int(i), int(j), int(tri_comp[i]), int(tri_comp[j]), m[0], m[1]))
        solver = "loop"
    audit_rows = []
    for i, j, a, b in hits[:audit]:
        for x, y in ((i, j), (j, i)):        # 命中可能来自任一方向，抽查要双向试
            Ti, Tj = co[tris[x] - 1], co[tris[y] - 1]
            nrm = np.cross(Tj[1] - Tj[0], Tj[2] - Tj[0])
            if np.max(np.abs(nrm)) <= 1e-18:
                continue
            done = False
            for e in range(3):
                p0, q0 = Ti[e], Ti[(e + 1) % 3]
                d0 = float(np.dot(nrm, p0 - Tj[0]))
                d1 = float(np.dot(nrm, q0 - Tj[0]))
                if d0 * d1 >= 0.0:
                    continue
                t = d0 / (d0 - d1)
                if t <= 1e-7 or t >= 1.0 - 1e-7:
                    continue
                pt = p0 + t * (q0 - p0)
                if _inside_2d(pt, Tj, nrm, margin):
                    audit_rows.append({"tri_edge": x, "tri_face": y, "part_i": a, "part_j": b,
                                       "cross_pt": [round(float(v), 5) for v in pt],
                                       "side_a": round(d0, 5), "side_b": round(d1, 5),
                                       "edge_len_m": round(float(np.linalg.norm(q0 - p0)), 5)})
                    done = True
                    break
            if done:
                break
    same = sum(1 for h in hits if h[2] == h[3])
    cross = len(hits) - same
    ang = np.array([h[4] for h in hits]) if hits else np.zeros(0)
    dep = np.array([h[5] for h in hits]) if hits else np.zeros(0)
    per_part = defaultdict(int)
    for h in hits:
        a, b = h[2], h[3]
        per_part[a] += 1
        if b != a:
            per_part[b] += 1
    parts = res["parts"]
    ranked = sorted(per_part.items(), key=lambda kv: -kv[1])[:top]
    out = {
        "file": repo_rel(path),
        "edge_margin": margin,
        "verts": nv, "tris": int(len(tris)), "parts": len(parts),
        "bbox_span": [round(float(v), 3) for v in span],
        "candidate_pairs": int(n_cand if fast else len(pairs)),
        # 截断 = 读数低估。这两项必须与 selfint_pairs 一起读（R38-F44）
        "candidate_pairs_cap": int(max_pairs),
        "truncated_tris": int(trunc_tris),
        "readout_truncated": bool(trunc_tris > 0),
        "selfint_pairs": len(hits),
        # 深度分档：0.5mm 以下在引擎里基本看不出来，10mm 以上是肉眼级穿插
        "depth_ge_0p5mm": int((dep >= 0.5).sum()),
        "depth_ge_2mm": int((dep >= 2.0).sum()),
        "depth_ge_10mm": int((dep >= 10.0).sum()),
        "depth_max_mm": round(float(dep.max()), 1) if len(dep) else 0.0,
        "angle_median_deg": round(float(np.median(ang)), 1) if len(ang) else 0.0,
        "same_part": same,
        "cross_part": cross,
        # 同件内部自交才是建模缺陷；跨件（衣层/发束叠着）本来就是分层资产常态。
        # 两个轴的计数分开报，判词才分得清「层叠」和「穿模」。
        "same_dep_ge_0p5mm": int(sum(1 for h in hits if h[2] == h[3] and h[5] >= 0.5)),
        "same_dep_ge_2mm": int(sum(1 for h in hits if h[2] == h[3] and h[5] >= 2.0)),
        "cross_dep_ge_0p5mm": int(sum(1 for h in hits if h[2] != h[3] and h[5] >= 0.5)),
        "rate_per_1k_tris": round(len(hits) / max(1, len(tris)) * 1000.0, 2),
        "worst_parts": [
            {"part": k, "verts": parts[k]["verts"], "same_part_of": parts[k]["shells"],
             "topo": parts[k].get("topo"), "hits": v} for k, v in ranked
        ],
        "solver": solver,               # batch=向量化路径 / loop=逐对（--legacy）
        "sec": round(time.time() - t0, 1),
        "audit_rows": audit_rows,
    }
    return out


def print_report(r):
    if "error" in r:
        print(f"{os.path.basename(r.get('file', '?'))}: {r['error']}")
        return
    print(f"\n== {r['file']} ==")
    print(f"  margin={r.get('edge_margin')} 三角 {r['tris']:,} / 件 {r['parts']} / 候选对 {r['candidate_pairs']:,} "
          f"→ 严格穿透 {r['selfint_pairs']} 对（同件 {r['same_part']} / 跨件 {r['cross_part']}）"
          f"｜每千面 {r['rate_per_1k_tris']} ｜ {r['sec']}s")
    if r.get("readout_truncated"):
        print(f"  ⚠ 候选对截断：{r['truncated_tris']} 个三角形撞到上限 {r['candidate_pairs_cap']}/三角形，"
              f"它们的后续候选未参与判定 → 以上穿透计数是**低估**（用 --max-pairs 放大重测）")
    if r.get("selfint_pairs"):
        print(f"  穿出深度：≥0.5mm {r['depth_ge_0p5mm']} / ≥2mm {r['depth_ge_2mm']} "
              f"/ ≥10mm {r['depth_ge_10mm']}，最大 {r['depth_max_mm']}mm；穿透角中位 {r['angle_median_deg']}°")
    for w in r["worst_parts"]:
        print(f"    #{w['part']:<4} 顶点 {w['verts']:>7,} 壳{w['same_part_of']} {w['topo'] or '-':<12} 命中 {w['hits']}")


def main():
    # 与 part_peek 同调用形状：`selfint_peek.py x.obj`（不带 --），也容忍 blender 的 `--`
    args = [x for x in sys.argv[1:] if x != "--"]
    _KV = ("--top", "--margin", "--audit", "--json", "--max-pairs")
    vals = {k: (args[args.index(k) + 1] if k in args else None) for k in _KV}
    skip = {i + 1 for i, x in enumerate(args) if x in _KV}
    paths = [x for i, x in enumerate(args) if not x.startswith("--") and i not in skip]
    top = int(vals["--top"]) if vals["--top"] else 8
    margin = float(vals["--margin"]) if vals["--margin"] else EDGE_MARGIN
    audit = int(vals["--audit"]) if vals["--audit"] else 0
    max_pairs = int(vals["--max-pairs"]) if vals["--max-pairs"] else MAX_PAIRS_PER_TRI
    legacy = "--legacy" in args
    json_out = vals["--json"]
    if not paths:
        print(__doc__)
        return 1
    results = []
    for p in paths:
        try:
            r = run(p, top=top, margin=margin, audit=audit, max_pairs=max_pairs,
                    fast=not legacy)
        except (ValueError, OSError) as e:
            print(f"[selfint_peek] {p} 读取失败：{e}")
            continue
        print_report(r)
        for a in r.get("audit_rows") or []:
            print(f"    抽查 面#{a['tri_edge']} 的边穿过 面#{a['tri_face']} @ {a['cross_pt']} "
                  f"（件 {a['part_i']}×{a['part_j']}，边长 {a['edge_len_m']}m，"
                  f"两端到面 {a['side_a']}/{a['side_b']}m）")
        results.append(r)
    if json_out:
        write_json(json_out, results if len(results) > 1 else results[0], indent=1)
        print(f"\njson → {json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
