# -*- coding: utf-8 -*-
"""seam_band_probe.py — 切缝权重台阶的量化 + 「窄带重分配」离线试算（不改文件）

    blender -b x.blend --python seam_band_probe.py -- \
        --parts arm_R,arm_L --bone DEF-spine.003 --deg 70 [--json out.json]

做三件事（全部只写读数，不保存 blend）：
1. 热边落在哪：离拆件切缝（网格边界环）多远、两端权重骨头是否「换段」；
2. 台阶有多陡：两端权重 L1 差、按骨分解的贡献差；
3. 试算两种候选（纯离线，用 LBS 近似直接算位移，不经过 Blender 渲染）：
   - `smooth_all_R{mm}`：带内所有权重做一次邻域平均（= 整件平滑的局部版）；
   - `spine_only_R{mm}`：带内**只重分 spine.* 的份额**，臂↔胸份额原样（本轮想验证的方案）。
   对每个候选报 spine.003 ±70 与 upper_arm.R −60 两档的 max / p99.9 / 尖刺占比。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib
import json
import sys
from collections import deque
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from pose import pose_util    # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402
import measure_metrics as mm  # noqa: E402


main_arm = riglib.main_arm


def verts_world(ob):
    me = ob.data
    mw = np.array(ob.matrix_world)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    return co @ mw[:3, :3].T + mw[:3, 3]


def edges_of(ob):
    e = np.empty(len(ob.data.edges) * 2, dtype=np.int64)
    ob.data.edges.foreach_get("vertices", e)
    return e.reshape(-1, 2)


def weights_of(ob, bone_names):
    """(V,B) 权重矩阵；列顺序 = bone_names（不在矩阵里的骨为 0）。"""
    bidx = {b: i for i, b in enumerate(bone_names)}
    W = np.zeros((len(ob.data.vertices), len(bone_names)))
    g2b = {}
    for g in ob.vertex_groups:
        if g.name in bidx:
            g2b[g.index] = bidx[g.name]
    for v in ob.data.vertices:
        for ge in v.groups:
            j = g2b.get(ge.group)
            if j is not None:
                W[v.index, j] = ge.weight
    s = W.sum(1, keepdims=True)
    return W / np.where(s > 1e-9, s, 1.0)


def boundary_dist(ob, E):
    """到网格边界（只是单面边的顶点）的图距离，单位米。"""
    n = len(ob.data.vertices)
    # 边被几个面用：用 loop 统计
    face_counts = {}
    for p in ob.data.polygons:
        vs = list(p.vertices)
        for i in range(len(vs)):
            a, b = vs[i], vs[(i + 1) % len(vs)]
            k = (min(a, b), max(a, b))
            face_counts[k] = face_counts.get(k, 0) + 1
    # 建邻接
    adj = [[] for _ in range(n)]
    for a, b in E:
        adj[a].append(b)
        adj[b].append(a)
    bound = {a for a, b in E if face_counts.get((min(a, b), max(a, b)), 0) == 1}
    bound |= {b for a, b in E if face_counts.get((min(a, b), max(a, b)), 0) == 1}
    dist = np.full(n, np.inf)
    rest = verts_world(ob)
    dq = deque()
    for v in bound:
        dist[v] = 0.0
        dq.append(v)
    while dq:
        u = dq.popleft()
        for w in adj[u]:
            step = float(np.linalg.norm(rest[u] - rest[w]))
            if dist[w] > dist[u] + step:
                dist[w] = dist[u] + step
                dq.append(w)
    return dist, len(bound)


def bone_mats(arm, names):
    """每根骨 (4,4) 世界矩阵：M = arm.matrix_world @ pose.matrix @ rest.inverted()。"""
    out = {}
    AW = np.array(arm.matrix_world)
    for b in names:
        pb = arm.pose.bones.get(b)
        if pb is None:
            out[b] = None
            continue
        M = np.array(pb.matrix) @ np.linalg.inv(np.array(pb.bone.matrix_local))
        out[b] = AW @ M
    return out


def disp_from_w(W, rest, mats, names):
    """LBS 位移 (V,3)：Σ_b w (M_b v) − v。权重未归一也按原样（Blender 会归一）。"""
    d = np.zeros_like(rest)
    for j, b in enumerate(names):
        M = mats.get(b)
        if M is None:
            continue
        p = rest @ M[:3, :3].T + M[:3, 3]
        d += W[:, j:j + 1] * (p - rest)
    return d


def edge_stats(rest, E, d, base, keep):
    cur = rest + d
    L0, L1 = base[keep], np.linalg.norm(cur[E[keep, 0]] - cur[E[keep, 1]], axis=1)
    r = L1 / L0
    sp = int(((r > mm.SPIKE_RATIO) & (L1 - L0 > mm.SPIKE_ABS_MM * 1e-3)).sum())
    return {"max": round(float(r.max()), 3), "p999": round(float(np.quantile(r, mm.P999_Q)), 3),
            "spikes": sp, "spike_rate": round(float(sp) / max(len(r), 1), 5)}


def smooth_band(W, E, dist, band_m, alpha, iters=1, pin=0.0):
    """带内权重做一次邻域平均（邻接矩阵稀疏，用边表累加）。"""
    n, nb = W.shape
    sel = np.where(dist <= band_m)[0]
    if len(sel) == 0:
        return W.copy(), 0
    nb_sum = np.zeros_like(W)
    nb_cnt = np.zeros(n)
    add = np.zeros(n, dtype=int)
    for a, b in E:
        if dist[a] <= band_m:
            nb_sum[a] += W[b]
            nb_cnt[a] += 1
        if dist[b] <= band_m:
            nb_sum[b] += W[a]
            nb_cnt[b] += 1
    W2 = W.copy()
    # 带缘一圈钉住（Dirichlet），避免平滑与未平滑交界处造新台阶；
    # 但「热区本身」不钉（dist≤10mm）：热边常就落在件边界上，钉住它等于保留缺陷。
    upd = (dist <= band_m - pin) | (dist <= 0.010)
    for _ in range(int(iters)):
        nb_sum[:] = 0.0
        nb_cnt[:] = 0.0
        for a, b in E:
            if upd[a]:
                nb_sum[a] += W2[b]
                nb_cnt[a] += 1
            if upd[b]:
                nb_sum[b] += W2[a]
                nb_cnt[b] += 1
        ok = nb_cnt > 0
        W2[ok] = (1 - alpha) * W2[ok] + alpha * (nb_sum[ok] / nb_cnt[ok, None])
        s_ = W2.sum(1, keepdims=True)
        W2 = W2 / np.where(s_ > 1e-9, s_, 1.0)
    return W2, len(sel)


def smooth_cols(W, E, dist, cols, band_m, alpha, iters=3):
    """只对指定骨列做带内平滑，其余列原样（再整行归一）。"""
    sub = W[:, cols].copy()
    n = W.shape[0]
    for _ in range(int(iters)):
        nb = np.zeros_like(sub)
        cnt = np.zeros(n)
        for a, b in E:
            if dist[a] <= band_m:
                nb[a] += sub[b]
                cnt[a] += 1
            if dist[b] <= band_m:
                nb[b] += sub[a]
                cnt[b] += 1
        ok = cnt > 0
        sub[ok] = (1 - alpha) * sub[ok] + alpha * (nb[ok] / cnt[ok, None])
    out = W.copy()
    out[:, cols] = sub
    ssum = out.sum(1, keepdims=True)
    return out / np.where(ssum > 1e-9, ssum, 1.0)


def hotband_dist(rest, E, seed_idx, cap=0.060):
    """到「热边端点」的图距离（米）；超过 cap 截断，用作以坏区为中心的平滑带。"""
    n = len(rest)
    adj = [[] for _ in range(n)]
    for a, b in E:
        adj[a].append(b)
        adj[b].append(a)
    d = np.full(n, np.inf)
    dq = deque()
    for v in seed_idx:
        d[v] = 0.0
        dq.append(v)
    while dq:
        u = dq.popleft()
        if d[u] >= cap:
            continue
        for w in adj[u]:
            step = float(np.linalg.norm(rest[u] - rest[w]))
            if d[w] > d[u] + step:
                d[w] = d[u] + step
                dq.append(w)
    return d


def pair_cols_from_hot(W, E, keep, r, names, thr=2.5, top=2):
    """从基准热边里取「换了哪两根骨」最多的若干对，返回这些骨列下标。"""
    e = E[keep]
    hot = r > thr
    cnt = {}
    for aa, bb in zip(e[hot, 0], e[hot, 1]):
        dv = W[aa] - W[bb]
        j1, j2 = np.argsort(-np.abs(dv))[:2]
        key = (min(int(j1), int(j2)), max(int(j1), int(j2)))
        cnt[key] = cnt.get(key, 0) + 1
    pairs = sorted(cnt, key=lambda k: -cnt[k])[:top]
    return sorted({j for k in pairs for j in k}), pairs, cnt


def spine_only(W, W2, names):
    """只改 spine.* 列，其余列保持；再整行归一（=「只重分脊柱份额」）。"""
    out = W.copy()
    sp = [i for i, b in enumerate(names) if b.startswith("DEF-spine.") or b.startswith("DEF-pelvis")]
    out[:, sp] = W2[:, sp]
    s = out.sum(1, keepdims=True)
    return out / np.where(s > 1e-9, s, 1.0)


def analyze_part(ob, arm, names, bones, degs):
    E = edges_of(ob)
    rest = verts_world(ob)
    base = np.linalg.norm(rest[E[:, 0]] - rest[E[:, 1]], axis=1)
    keep = mm.keep_mask(base)
    W = weights_of(ob, names)
    dist, nb = boundary_dist(ob, E)

    # ---- 第一遍：摆每根骨每档，收集基准读数、热边、热区种子、翻的骨列 ----
    poses, seeds, union_cols = {}, [], set()
    for bone in bones:
        pb = arm.pose.bones.get(bone)
        if pb is None:
            continue
        for deg in degs:
            pose_util.unmute_all()
            pose_util.mute(pb)
            pose_util.set_world(pb, "x", deg)
            bpy.context.view_layer.update()
            mats = bone_mats(arm, names)
            cur = rest + disp_from_w(W, rest, mats, names)
            L0, L1 = base[keep], np.linalg.norm(cur[E[keep, 0]] - cur[E[keep, 1]], axis=1)
            r = L1 / L0
            e = E[keep]
            hot = r > 2.5
            key = "%s_%+d" % (bone, deg)
            poses[key] = {"mats": mats, "r": r, "e": e, "hot": hot,
                          "base": edge_stats(rest, E, cur - rest, base, keep)}
            if hot.any():
                seeds.extend(np.unique(np.concatenate([e[hot, 0], e[hot, 1]])))
                cols, _p, _c = pair_cols_from_hot(W, E, keep, r, names, top=1)
                union_cols |= set(cols)
    pose_util.unmute_all()

    hd = hotband_dist(rest, E, np.unique(seeds)) if seeds else dist
    cands = {"base": W}
    cands["hotband_all_R40_it10"] = smooth_band(W, E, hd, 0.040, 1.0, iters=10)[0]
    cands["pinned_R40_it60"] = smooth_band(W, E, hd, 0.040, 1.0, iters=60, pin=0.008)[0]
    cands["pinned_R60_it60"] = smooth_band(W, E, hd, 0.060, 1.0, iters=60, pin=0.010)[0]
    if union_cols:
        cands["pairunion_R40_it10"] = smooth_cols(W, E, hd, sorted(union_cols), 0.040, 1.0, iters=10)

    out = {"part": ob.name, "verts": len(rest), "boundary_verts": nb,
           "edges": int(keep.sum()), "pair_cols": sorted(names[j] for j in union_cols),
           "cases": {}}
    for key, pc in poses.items():
        mats, r, e, hot = pc["mats"], pc["r"], pc["e"], pc["hot"]
        i = int(r.argmax())
        a, b = e[i]
        wset = lambda vi: {names[j]: round(float(W[vi, j]), 3) for j in np.where(W[vi] > 0.05)[0]}
        pairs = {}
        for aa, bb in zip(e[hot, 0], e[hot, 1]):
            dv = W[aa] - W[bb]
            j1, j2 = np.argsort(-np.abs(dv))[:2]
            k2 = "%s↔%s" % tuple(sorted([names[j1], names[j2]]))
            pairs[k2] = pairs.get(k2, 0) + 1
        sims = {k: edge_stats(rest, E, disp_from_w(Wc, rest, mats, names), base, keep)
                for k, Wc in cands.items()}
        out["cases"][key] = {
            "base": pc["base"], "sim": sims, "hot": int(hot.sum()),
            "hot_within_10mm": int((dist[e[hot, 0]] <= 0.010).sum()) if hot.any() else 0,
            "worst_edge_mm": round(float(base[keep][i] * 1000), 2),
            "worst_endpoints": [wset(a), wset(b)],
            "weight_l1_diff": round(float(np.abs(W[a] - W[b]).sum()), 3),
            "worst_at": [round(float(v), 3) for v in (0.5 * (rest[a] + rest[b]))],
            "worst_dist_mm": round(float(dist[a]) * 1000, 1),
            "hot_pairs": dict(sorted(pairs.items(), key=lambda kv: -kv[1])[:3]),
        }
    # 臂探针档
    pba = arm.pose.bones.get("DEF-upper_arm.R")
    if pba is not None:
        pose_util.unmute_all()
        pose_util.mute(pba)
        pose_util.set_world(pba, "x", -60)
        bpy.context.view_layer.update()
        mats = bone_mats(arm, names)
        out["cases"]["upper_arm.R_-60"] = {
            "base": edge_stats(rest, E, disp_from_w(W, rest, mats, names), base, keep),
            "sim": {k: edge_stats(rest, E, disp_from_w(Wc, rest, mats, names), base, keep)
                    for k, Wc in cands.items()}, "hot": 0}
    pose_util.unmute_all()
    return out


def main():
    o = parse_kv_argv()
    parts = [p for p in str(o.get("parts", "arm_R")).split(",") if p]
    bones = [b.strip() for b in str(o.get("bones", "DEF-spine.002,DEF-spine.003,DEF-spine.004")).split(",") if b.strip()]
    degs = [float(x) for x in str(o.get("degs", "-70,70")).split(",") if x.strip()]
    arm = main_arm()
    if arm is None:
        print("SEAM 找不到骨架", file=sys.stderr)
        return 2
    names = [b.name for b in arm.data.bones if b.use_deform]
    rows = {}
    for part in parts:
        ob = bpy.data.objects.get(part)
        if ob is None:
            print("SEAM 缺件 %s" % part, file=sys.stderr)
            continue
        rows[part] = analyze_part(ob, arm, names, bones, degs)
    js = o.get("json")
    if js:
        Path(str(js)).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    for part, info in rows.items():
        for tag, c in info["cases"].items():
            b = c["base"]
            print("SEAM %-6s %-18s base max %5.2f p99.9 %5.2f 尖刺 %4.1f%%｜热边 %d（≤10mm %d）"
                  % (part, tag, b["max"], b["p999"], b["spike_rate"] * 100,
                     c.get("hot", 0), c.get("hot_within_10mm", 0)))
            best = min((v["p999"], k) for k, v in c["sim"].items() if k != "base")
            print("       最好候选 %-24s p99.9 %5.2f（base %5.2f）｜换骨 %s"
                  % (best[1], best[0], b["p999"], c.get("hot_pairs")))
    return 0

if __name__ == "__main__":
    sys.exit(main())
