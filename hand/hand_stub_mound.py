# -*- coding: utf-8 -*-
"""hand_stub_mound.py — 把多出来的那根细指管压成掌侧肉垫（可逆仿射，不改拓扑）

    blender -b asset.blend -P _rigcheck/hand_stub_mound.py -- \
        --side R [--part arm_R] [--expect 5] [--axis 0.32] [--rad 1.35] [--save out.blend] [--json o.json]

背景（ADR-009 §二十.65 十九补五/补六/补七）：
  koharu `fix_wrist` 的 R 手有 6 根指管（L 手 5 根，正常手应是 5 根=4 指+拇指）。三种处置都试过：
    · 顶点朝邻指位移 → 数字 6→5，但褶皱：边长比 p95 2.87×、max 3.72×、2 处自交折叠；
    · 沿蹼口切掉再补面 → bmesh 的边界环读不成闭合环（holes_fill / triangle_fill 都出 0 面），
      卡在拓扑层，暂不做；
    · 本脚本：**在指管自己的局部坐标系里做仿射压缩**（轴向 0.32、径向 1.35）：基座环轴向
      坐标不变（a≈0），径向仍按 rad 扩展（现状实现，由 test_hand_stub_mound 锁定）；不改拓扑、可逆。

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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from proc_io import write_json  # noqa: E402
from hand.hand_stub_common import parse_stub_options, pick_stub  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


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


def _parse_options(o):
    out = parse_stub_options(o)
    out["axis"] = float(o.get("axis", 0.32))
    out["rad"] = float(o.get("rad", 1.35))
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    opts = _parse_options(o)
    from core import pose_prims as ps
    import hand_views as hv
    from core import mesh_guard as mg
    from core import hand_finger_count as fc

    side, expect = opts["side"], opts["expect"]
    bone = "DEF-hand." + side
    pn = opts["part"] or fc.pick_part(bone, "arm_" + side)
    m = bpy.data.objects[pn]
    V = ps._co(m).astype(float)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges])
    hand = hv._hand_verts(m, bone)
    r = fc.count_side(side, pn, bone)
    tips = [int(np.argmin(np.linalg.norm(V - np.array(p), axis=1))) for _d, p in r["points"]]
    own, D = hv.geodesic_partition(V, E, hand, tips)
    counts = hv.counts_from_partition(own, np.isin(np.arange(len(V)), hand), tips)
    k, part = pick_stub(counts, own, hand, expect)
    if k is None:
        print("MOUND SKIP " + side + " 指尖已是 " + str(len(tips)) + "（不需处置）")
        return 0
    V2, S, base, u = mound(V, E, tips[k], D[k], part, axis=opts["axis"], rad=opts["rad"])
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

    st = mg.ratio_stats(V, P1, E, moved)
    selfx = mg.near_nonadjacent(P1, E, moved)
    r2 = fc.count_side(side, pn, bone)              # 改完立刻重数
    v = mg.verdict(st, selfx)
    res = {"side": side, "part": pn, "bone": bone, "stub_part": k,
           "stub_verts": int(len(S)), "stub_mm": round(float(1000 * np.linalg.norm(V[tips[k]] - base)), 1),
           "tips_before": len(tips), "tips_after": len(r2["points"]),
           "edge": st, "self_intersect": selfx,
           "axis": opts["axis"], "rad": opts["rad"],
           "guard": v}
    print("MOUND " + side + "｜stub#" + str(k) + " " + str(len(S)) + " 顶点 " + str(res["stub_mm"])
          + "mm → 指尖 " + str(res["tips_before"]) + "→" + str(res["tips_after"])
          + "｜触边 median " + str(st.get("median")) + " p95 " + str(st.get("p95"))
          + " max " + str(st.get("max")) + "｜自交 " + str(selfx))
    jp = opts["json"]
    if jp:
        write_json(jp, res, indent=1)
        print("MOUND json -> " + jp)
    sp = opts["save"]
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=sp)
        print("MOUND saved -> " + sp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
