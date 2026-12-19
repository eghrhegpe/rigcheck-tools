# -*- coding: utf-8 -*-
"""hair_weld_diag.py — 焊接到底「动了什么」：位移 / 法线夹角 / 主导骨分歧

为什么要有它（2026-12-11）：焊完之后观感变「诡异」，可能是三件完全不同的事——
  1) 顶点真的动了（位置被并到别处）；
  2) 位置没动，但法线被并平（折边消失 → 着色变油）；
  3) 位置和法线都没变，但权重被并成一份（两段骨驱动的顶点现在只能跟一根骨 →
     一摆就整片偏）。
三者修法完全不同，必须先分开量。

口径：按位置把顶点分组成「可能是同一处切口」的簇，然后逐簇报
  - 组内最大位置离差（真实几何位移上限）
  - 组内法线最大夹角（焊接会不会抹平折边）
  - 组内主导顶点组是否一致（焊接会不会合并权重来源）

用法:
  blender -b --factory-startup in.blend -P hair_weld_diag.py -- tripo_part_0 [eps_mm]
"""
import sys
from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import math

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
name = argv[0] if argv else "tripo_part_0"
eps = (float(argv[1]) if len(argv) > 1 else 0.01) / 1000.0

ob = bpy.data.objects[name]
me = ob.data
me.calc_normals_split() if hasattr(me, "calc_normals_split") else None

# 分裂法线（审查 P1：顶点法线看不到同一位置不同 loop 的着色分歧）。
# 按顶点聚合 loop normal：同位置异壳各带各的 loop normal，逐对取最大夹角。
loop_nrm = {}
for li in range(len(me.loops)):
    loop_nrm.setdefault(me.loops[li].vertex_index, []).append(me.loops[li].normal.copy())
nrm = []
for v in me.vertices:
    ns = loop_nrm.get(v.index, [])
    nrm.append(ns[0] if len(ns) == 1 else ns)   # 单元素退化为旧口径

# 主导顶点组
gnames = [g.name for g in ob.vertex_groups]
dom = []
for v in me.vertices:
    best, bw = -1, -1.0
    for g in v.groups:
        if g.weight > bw:
            bw, best = g.weight, g.group
    dom.append(gnames[best] if best >= 0 else "-")

# 按位置分组（1e-5 m = 0.01mm 量级）
key_of = defaultdict(list)
for v in me.vertices:
    key_of[(round(v.co.x / eps), round(v.co.y / eps), round(v.co.z / eps))].append(v.index)

groups = [g for g in key_of.values() if len(g) > 1]
print("WELDDIAG eps=%.3fmm groups=%d verts_in_groups=%d"
      % (eps * 1000, len(groups), sum(len(g) for g in groups)))

max_shift = 0.0
angles = []
multi_bone = 0
l1s = []
angles_gt = defaultdict(int)
for g in groups:
    co = [me.vertices[i].co for i in g]
    for i in range(len(co)):
        for j in range(i + 1, len(co)):
            max_shift = max(max_shift, (co[i] - co[j]).length)
    sp = 0.0
    for i in range(len(g)):
        for j in range(i + 1, len(g)):
            ni, nj = nrm[g[i]], nrm[g[j]]
            pairs = [(a, b) for a in (ni if isinstance(ni, list) else [ni])
                     for b in (nj if isinstance(nj, list) else [nj])]
            for a, b in pairs:
                sp = max(sp, a.angle(b, 0.0))
    angles.append(sp)
    angles_gt["gt30" if sp > math.radians(30) else "le30"] += 1
    angles_gt["gt60" if sp > math.radians(60) else "le60"] += 1
    angles_gt["gt90" if sp > math.radians(90) else "le90"] += 1
    if len({dom[i] for i in g}) > 1:
        multi_bone += 1
    # 权重向量 L1 距离（审查 P1：主导骨一致不代表权重一致）
    def wvec(i):
        return {gnames[gg.group]: gg.weight for gg in me.vertices[i].groups if gg.weight > 0}
    l1_max = 0.0
    for i in range(len(g)):
        for j in range(i + 1, len(g)):
            wi, wj = wvec(g[i]), wvec(g[j])
            keys = set(wi) | set(wj)
            l1_max = max(l1_max, sum(abs(wi.get(k, 0) - wj.get(k, 0)) for k in keys))
    l1s.append(l1_max)

angles.sort()
n = len(angles)


def q(p):
    return math.degrees(angles[min(n - 1, int(p * n))]) if n else 0.0


print("WELDDIAG shift_max %.4fmm  (位置上界，理论上应为 0)" % (max_shift * 1000))
print("WELDDIAG normal_spread_deg p50 %.1f p90 %.1f p99 %.1f max %.1f"
      % (q(.5), q(.9), q(.99), math.degrees(angles[-1]) if n else 0))
print("WELDDIAG groups_with_normal_spread >30deg %d (%.1f%%)  >60deg %d (%.1f%%)  >90deg %d (%.1f%%)"
      % (angles_gt["gt30"], 100.0 * angles_gt["gt30"] / max(1, n),
         angles_gt["gt60"], 100.0 * angles_gt["gt60"] / max(1, n),
         angles_gt["gt90"], 100.0 * angles_gt["gt90"] / max(1, n)))
print("WELDDIAG groups_spanning_different_bones %d / %d (%.1f%%)"
      % (multi_bone, n, 100.0 * multi_bone / max(1, n)))
ls = sorted(l1s)
print("WELDDIAG weight_l1 p50 %.3f p90 %.3f max %.3f"
      % (ls[n // 2], ls[int(n * .9)], ls[-1]) if n else "WELDDIAG weight_l1 (none)")
