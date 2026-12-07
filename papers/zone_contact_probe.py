# -*- coding: utf-8 -*-
"""zone_contact_probe.py — 件与「手臂链 / 发骨」的接触率，用来给件分类器找一条几何判据

     blender -b x.blend -P papers/zone_contact_probe.py -- [--out z.json] [--near 0.025]

为什么：`weight_rebind.zone_bones` 对 `hair_long*` 有单独一条分支（只给「自己那条链 + 头骨」），
芦花那件**名叫 hair、其实是连体外套**的壳因此 100% 挂到 `DEF-spine.006`，抬臂 0 位移，G6 反而
1.00× 假绿。名字不可信 → 需要一条**几何判据**：真发束不会贴着上臂/前臂骨，带袖的外套会。

输出每件：
  arm%  顶点到「肩/上臂/前臂/手」骨段 ≤ near 的占比（袖子指标）
  hair% 顶点到 `DEF-hair_*` 骨段 ≤ near 的占比（发束指标）
  n     顶点数，dom 主导骨

只读，不改文件。
"""
from __future__ import annotations

import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OUT = OPT.get("--out")
NEAR = float(OPT.get("--near", 0.025))

ARM_PREFIX = ("DEF-shoulder", "DEF-upper_arm", "DEF-forearm", "DEF-hand",
              "DEF-palm", "DEF-thumb", "DEF_f_index", "DEF_f_middle",
              "DEF_f_ring", "DEF_f_pinky")

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda o: len(o.data.bones))
segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}


def mind(pts, names):
    names = [n for n in names if n in segs]
    if not names or not pts.size:
        return np.full(len(pts), 9.9)
    best = np.full(len(pts), 9.9)
    for n in names:
        a, b = segs[n]
        ab = b - a
        den = float((ab * ab).sum())
        if den < 1e-12:
            d = np.linalg.norm(pts - a, axis=1)
        else:
            t = np.clip(((pts - a) @ ab) / den, 0.0, 1.0)
            d = np.linalg.norm(pts - (a + t[:, None] * ab), axis=1)
        best = np.minimum(best, d)
    return best


rows = []
for o in [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" for m in o.modifiers)]:
    mw = o.matrix_world
    pts = np.array([mw @ v.co for v in o.data.vertices])
    arm_d = mind(pts, [n for n in segs if n.startswith(ARM_PREFIX)])
    hair_d = mind(pts, [n for n in segs if n.startswith("DEF-hair")])
    tot = {}
    for v in o.data.vertices:
        for g in v.groups:
            nm = o.vertex_groups[g.group].name
            tot[nm] = tot.get(nm, 0.0) + g.weight
    dom = max(tot, key=tot.get) if tot else ""
    rows.append({"part": o.name, "n": len(o.data.vertices),
                 "arm_pct": round(100.0 * float((arm_d <= NEAR).mean()), 1),
                 "hair_pct": round(100.0 * float((hair_d <= NEAR).mean()), 1),
                 "arm_min_mm": round(float(arm_d.min()) * 1000.0, 1),
                 "hair_min_mm": round(float(hair_d.min()) * 1000.0, 1),
                 "dom": dom})

rows.sort(key=lambda r: -r["arm_pct"])
print("ZONE_CONTACT near=%.3fm parts=%d" % (NEAR, len(rows)))
for r in rows[:18]:
    print("  %-18s n=%4d arm%%=%5.1f hair%%=%5.1f arm_min=%6.1fmm hair_min=%6.1fmm dom=%s"
          % (r["part"], r["n"], r["arm_pct"], r["hair_pct"], r["arm_min_mm"],
             r["hair_min_mm"], r["dom"]))
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"near": NEAR, "parts": rows}, f, ensure_ascii=False, indent=1)
    print("OUT", OUT)
