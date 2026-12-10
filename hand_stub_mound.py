# -*- coding: utf-8 -*-
"""hand_stub_mound.py — 把多出来的那根细指管压成掌侧肉垫（可逆仿射，不改拓扑）

    blender -b asset.blend -P _rigcheck/hand_stub_mound.py -- \
        --side R [--part arm_R] [--expect 5] [--axis 0.32] [--rad 1.35] [--save out.blend] [--json o.json]

背景（ADR-009 §二十.65 十九补五/补六/补七）：
  koharu `fix_wrist` 的 R 手有 6 根指管（L 手 5 根，正常手应是 5 根=4 指+拇指）。三种处置都试过：
    · 顶点朝邻指位移 → 数字 6→5，但褶皱：边长比 p95 2.87×、max 3.72×、2 处自交折叠；
    · 沿蹼口切掉再补面 → bmesh 的边界环读不成闭合环（holes_fill / triangle_fill 都出 0 面），
      卡在拓扑层，暂不做；
    · 本脚本：**在指管自己的局部坐标系里做仿射压缩**（轴向 0.32、径向 1.35），基座环不动
      （轴向坐标 a≈0 的顶点原地），所以不会折叠、不改拓扑、可逆（反着缩回去即可）。

判据由脚本自己算，不靠看图：
  tips        压完重数指尖（期望 expect，默认 5）
  edge ratio  触边 max(old/new, new/old) 的 median / p95 / max
  self_int    移动点 2mm 内非邻接顶点命中数（0 才算干净）

⚠ 这是**外形上的临时处置**，不是解剖修复：多余指位会留一个 ~20mm 肉垫，
  真正的解法仍是手部局部重拓扑或重生成（ADR 十九补七）。
"""
import json
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def ratio_stats(P0, P1, E, moved):
    mv = set(int(i) for i in moved)
    L0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
    L1 = np.linalg.norm(P1[E[:, 0]] - P1[E[:, 1]], axis=1)
    t = np.array([(int(a) in mv) or (int(b) in mv) for a, b in E])
    r = np.sort(np.maximum(L1[t] / np.maximum(L0[t], 1e-9), L0[t] / np.maximum(L1[t], 1e-9)))
    return {"edges": int(t.sum()), "median": round(float(np.median(r)), 2),
            "p95": round(float(r[min(int(0.95 * len(r)), len(r) - 1)]), 2),
            "max": round(float(r[-1]), 2)}


def near_nonadjacent(P, E, moved, tol=0.002):
    """自交粗检：移动点到非邻接顶点过近的命中数（网格哈希，不依赖 kdtree）。"""
    mv = [int(i) for i in moved]
    if not mv:
        return 0
    adj = {}
    for a, b in E:
        adj.setdefault(int(a), set()).add(int(b))
        adj.setdefault(int(b), set()).add(int(a))
    cell = tol * 2.0
    grid = {}
    for i, p in enumerate(P):
        grid.setdefault(tuple((p // cell).astype(int)), []).append(i)
    bad = 0
    for v in mv:
        c = tuple((P[v] // cell).astype(int))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((c[0] + dx, c[1] + dy, c[2] + dz), ()):
                        if j == v or j in adj.get(v, ()):
                            continue
                        if np.linalg.norm(P[j] - P[v]) < tol:
                            bad += 1
    return bad


def mound(V, E, tip, dist, part_verts, axis=0.32, rad=1.35):
    """纯函数：把 part_verts 那根指管按局部轴压扁，返回 (新顶点, 该件顶点下标, 基座, 轴)。"""
    S = np.array(sorted(part_verts))
    P = V[S]
    d = dist[S]
    base = P[d >= d.max() - 0.004].mean(0)          # 基座＝离指尖最远那一圈
    u = V[tip] - base
    u = u / (np.linalg.norm(u) + 1e-12)
    ax = P - base
    along = (ax @ u)[:, None] * u
    radial = ax - along
    V2 = V.copy()
    V2[S] = base + along * float(axis) + radial * float(rad)
    return V2, S, base, u


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    import pose_sweep as ps
    import hand_views as hv
    import finger_count as fc

    side = str(o.get("side", "R")).upper()[:1]
    bone = "DEF-hand." + side
    pn = o.get("part") or fc.pick_part(bone, "arm_" + side)
    m = bpy.data.objects[pn]
    V = ps._co(m).astype(float)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges])
    hand = hv._hand_verts(m, bone)
    r = fc.count_side(side, pn, bone)
    tips = [int(np.argmin(np.linalg.norm(V - np.array(p), axis=1))) for _d, p in r["points"]]
    own, D = hv.geodesic_partition(V, E, hand, tips)
    counts = hv.counts_from_partition(own, np.isin(np.arange(len(V)), hand), tips)
    expect = int(o.get("expect", 5))
    if len(tips) <= expect:
        print("MOUND SKIP " + side + " 指尖已是 " + str(len(tips)) + "（不需处置）")
        return 0
    k = int(np.argmin(counts))                      # 最瘦那根＝多出来的
    part = set(i for i in range(len(V)) if i in set(hand) and own[i] == k)
    V2, S, base, u = mound(V, E, tips[k], D[k], part,
                           axis=float(o.get("axis", 0.32)), rad=float(o.get("rad", 1.35)))
    moved = [int(i) for i in S if np.linalg.norm(V2[int(i)] - V[int(i)]) > 1e-9]
    M = np.array(m.matrix_world)
    Minv = np.linalg.inv(M[:3, :3])
    from mathutils import Vector
    for i in moved:
        m.data.vertices[i].co += Vector(Minv @ (V2[i] - V[i]))
    vg = m.vertex_groups.get("probe_mound_" + side) or m.vertex_groups.new(name="probe_mound_" + side)
    vg.add(moved, 1.0, "REPLACE")
    m.data.update()
    P1 = ps._co(m).astype(float)

    st = ratio_stats(V, P1, E, moved)
    selfx = near_nonadjacent(P1, E, moved)
    r2 = fc.count_side(side, pn, bone)              # 改完立刻重数
    res = {"side": side, "part": pn, "bone": bone, "stub_part": k,
           "stub_verts": int(len(S)), "stub_mm": round(float(1000 * np.linalg.norm(V[tips[k]] - base)), 1),
           "tips_before": len(tips), "tips_after": len(r2["points"]),
           "edge": st, "self_intersect": selfx,
           "axis": float(o.get("axis", 0.32)), "rad": float(o.get("rad", 1.35))}
    print("MOUND " + side + "｜stub#" + str(k) + " " + str(len(S)) + " 顶点 " + str(res["stub_mm"])
          + "mm → 指尖 " + str(res["tips_before"]) + "→" + str(res["tips_after"])
          + "｜触边 median " + str(st.get("median")) + " p95 " + str(st.get("p95"))
          + " max " + str(st.get("max")) + "｜自交 " + str(selfx))
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("MOUND json -> " + jp)
    sp = o.get("save")
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=sp)
        print("MOUND saved -> " + sp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
