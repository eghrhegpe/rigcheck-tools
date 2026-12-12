# -*- coding: utf-8 -*-
"""hand_geo_guard.py — 手部改件前后必须过：边长比 p95 ≤ 1.30 且自交 0（否则 FAIL）

    blender -b new.blend -P _rigcheck/hand_geo_guard.py -- \
        --ref old.blend --part arm_R [--side R] [--p95-max 1.30] [--tol 2] [--json o.json]

它回答的问题只有一个：**你这次对手做的处置，是修了还是糊了**。
「6 指→5 指」这类处置在指尖计数上都能过，代价全落在几何上；这条闸门就是那道反向检查
（ADR-009 §二十.65 十九补八，实测两例：朝邻指位移 p95 2.87×/自交 2，仿射压扁 p95 4.37×）。

口径：
  · 基线必须**同拓扑**（顶点数、边数一致），否则直接 SKIP 报「拓扑已变」——重拓扑后的件
    不能用索引比对，得另做配准；
  · 只统计「有顶点移动过」的边（阈值 eps 0.1mm），未动区域不参与打分；
  · 自交是顶点邻近粗检（tol 默认 2mm），不抓细长三角斜穿；
  · 判词 PASS 不代表「手变好看了」，只代表「这次处置没把几何弄脏」。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

from mesh import mesh_guard as mg


def _edges(ob):
    return np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges])


def compare(P0, P1, E, p95_max=mg.P95_MAX, tol=0.002):
    """纯函数：给两套同拓扑坐标，出判词字典。"""
    moved = mg.moved_indices(P0, P1)
    st = mg.ratio_stats(P0, P1, E, moved)
    selfx = mg.near_nonadjacent(P1, E, moved, tol=tol)
    v = mg.verdict(st, selfx, p95_max=p95_max)
    return {"moved": len(moved), "edge": st, "self_intersect": int(selfx),
            "p95_max": float(p95_max), **v}


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    ref_path = o.get("ref")
    if not ref_path or not os.path.exists(ref_path):
        print("HAND_GEO SKIP 需要 --ref <基线 blend>")
        return 1
    pn = o.get("part")
    side = str(o.get("side", "")).upper()[:1]
    if not pn:
        if not side:
            print("HAND_GEO SKIP 需要 --part 或 --side")
            return 1
        import finger_count as fc
        pn = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(pn)
    if m is None or m.type != "MESH":
        print("HAND_GEO SKIP 当前件里没有网格 " + str(pn))
        return 1
    P1 = np.array([v.co[:] for v in m.data.vertices], dtype=float)
    E1 = _edges(m)

    with bpy.data.libraries.load(os.path.abspath(ref_path), link=False) as (src, dst):
        names = [n for n in src.objects if n == pn]
        dst.objects = names
    ref = dst.objects[0] if names else None
    if ref is None or ref.type != "MESH":
        print("HAND_GEO SKIP 基线里没有同名网格 " + str(pn))
        return 1
    P0 = np.array([v.co[:] for v in ref.data.vertices], dtype=float)
    E0 = _edges(ref)

    if P0.shape != P1.shape or E0.shape != E1.shape:
        res = {"part": pn, "verdict": "SKIP", "why": "拓扑已变（顶点 %d→%d、边 %d→%d），索引不可比，需配准"
               % (len(P0), len(P1), len(E0), len(E1))}
        print("HAND_GEO SKIP %s 拓扑已变 顶点 %d→%d｜边 %d→%d（索引不可比，需配准）"
              % (pn, len(P0), len(P1), len(E0), len(E1)))
        if o.get("json"):
            with open(o["json"], "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
            print("HAND_GEO json -> " + str(o["json"]))
        return 0

    res = compare(P0, P1, E0 if E0.shape == E1.shape else E1,
                  p95_max=float(o.get("p95-max", mg.P95_MAX)),
                  tol=float(o.get("tol", 2.0)) / 1000.0)
    print("HAND_GEO " + res["verdict"] + " " + str(pn) + "｜动点 " + str(res["moved"])
          + "｜触边 " + str(res["edge"]["edges"]) + " p95 " + str(res["edge"]["p95"])
          + " max " + str(res["edge"]["max"]) + "｜自交 " + str(res["self_intersect"])
          + ("｜" + "；".join(str(x) for x in res["why"]) if res["why"] else ""))
    res["part"] = pn
    if o.get("json"):
        with open(o["json"], "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("HAND_GEO json -> " + str(o["json"]))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
