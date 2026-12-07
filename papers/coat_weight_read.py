# -*- coding: utf-8 -*-
"""coat_weight_read.py — 外套里"吃臂权重"的顶点到底离臂骨多远、落在哪

    blender -b x.blend -P papers/coat_weight_read.py -- [--part coat_01] [--w 0.20]

用途：`weight_rebind` 的袖子半径门是 5cm，但 A-pose 下前襟整片都贴着臂骨，
半径门挡不住"整片前襟被抬成披风"。先量：吃臂权重（>w）的顶点到臂骨的最大距离、
沿臂骨投影 t 的分布、x/z 跨度，才知道该收半径还是改用"沿骨投影"。
"""
from __future__ import annotations

import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
PART = OPT.get("--part", "coat_01")
W_MIN = float(OPT.get("--w", 0.20))

ARM = ("DEF-shoulder", "DEF-upper_arm", "DEF-forearm", "DEF-hand", "DEF-palm",
       "DEF-thumb", "DEF-f_index", "DEF_f_middle", "DEF_f_ring", "DEF_f_pinky")

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda o: len(o.data.bones))
segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}
ob = bpy.data.objects[PART]
pts = np.array([v.co[:] for v in ob.data.vertices])

aw = np.zeros(len(pts))
for v in ob.data.vertices:
    for g in v.groups:
        nm = ob.vertex_groups[g.group].name
        if nm.startswith(ARM):
            aw[v.index] += g.weight

pick = aw > W_MIN
print("COAT_READ part=%s n=%d arm_w>%.2f n=%d (%.1f%%)"
      % (PART, len(pts), W_MIN, int(pick.sum()), 100.0 * pick.mean()))

best = np.full(len(pts), 9.9)
tbest = np.zeros(len(pts))
for n in [b for b in segs if b.startswith(ARM)]:
    a, b = segs[n]
    ab = b - a
    den = float((ab * ab).sum()) or 1e-9
    t = np.clip(((pts - a) @ ab) / den, 0.0, 1.0)
    d = np.linalg.norm(pts - (a + t[:, None] * ab), axis=1)
    m = d < best
    best[m] = d[m]
    tbest[m] = t[m]

for q in (50, 90, 99, 100):
    print("  dist p%-3d %6.1f mm" % (q, np.percentile(best[pick] * 1000, q)))
print("  t 分位 50/90/99: %.2f / %.2f / %.2f"
      % tuple(np.percentile(tbest[pick], [50, 90, 99])))
sub = pts[pick]
print("  x[%.3f,%.3f] z[%.3f,%.3f]" % (sub[:, 0].min(), sub[:, 0].max(),
                                        sub[:, 2].min(), sub[:, 2].max()))
print("  全件 x[%.3f,%.3f] z[%.3f,%.3f]" % (pts[:, 0].min(), pts[:, 0].max(),
                                            pts[:, 2].min(), pts[:, 2].max()))
# 分带：离臂骨 <3cm / 3-5cm / >5cm 各占多少（看半径门有没有用）
for lo, hi in ((0.0, 0.03), (0.03, 0.05), (0.05, 0.08), (0.08, 9.9)):
    m = pick & (best >= lo) & (best < hi)
    print("  band %.0f-%.0fmm: %d" % (lo * 1000, (hi if hi < 9 else 999) * 1000, int(m.sum())))
