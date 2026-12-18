# -*- coding: utf-8 -*-
"""foot_claim.py — 让「脚骨主导脚」：把踝下区域的脚骨权重抬到下限，其余组按比例让位

    blender -b --factory-startup -P _rigcheck/foot_claim.py -- <in.blend> <out.blend> \
        --side R [--floor 0.90] [--band 12] [--report r.json]

为什么要有（2026-12-10）：`congyu_sym_animated` 左脚 531 顶点里 `DEF-foot.L` 最高只 0.45、
`koharu_dessert_2k_refit_bind` 右脚最高 0.78 —— 属于「脚骨没主导任何顶点」，
探针只能报 `NO_FOOT_VERTS`、ratio 记 NA。这类缺陷不在接缝带上，靠 `wsmooth_band` 治不了，
也不是权重台阶，所以要在源头补一条：**踝下区域的脚骨权重不低于 floor**。

做法（只动权重，不动几何/骨架）：
  1. 取该侧 `DEF-foot.{S}` 权重 > 0 的顶点（有脚权、但可能被小腿/`.001` 摊薄）；
  2. 再按高度过滤：只取踝骨（`ORG-foot.{S}`/`DEF-foot.{S}` 头）以下 `--band` mm 内，避免改到小腿；
  3. 对每个顶点：`w_foot ← max(w_foot, floor)`，其余组按 `(1 - w_foot) / 原余量和` 等比缩放；
  4. 全组归一（余量和为 0 时把差额全给脚骨）。

判据：改完 `DEF-foot.{S}` 的最大权重须 ≥ floor，且被改顶点数 > 0；否则脚本非零退出，
避免「跑了但什么也没改」被当成修好。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core import cli
import json
import sys

import bpy

argv = _argv()
SRC, OUT = argv[0], argv[1]
opt = cli.opt_in(argv)
SIDE = opt("--side", "R")
FLOOR = opt("--floor", 0.90)
BAND = opt("--band", 12.0)
REPORT = opt("--report", "")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
mz = arm.matrix_world

ankle = None
for bn in (f"ORG-foot.{SIDE}", f"DEF-foot.{SIDE}", f"foot.{SIDE}"):
    b = arm.data.bones.get(bn)
    if b:
        ankle = (mz @ b.head_local).z
        break
if ankle is None:
    print("FOOTCLAIM", json.dumps({"error": "NO_ANKLE_BONE"}, ensure_ascii=False))
    sys.exit(2)

best = None
for m in [o for o in bpy.data.objects if o.type == 'MESH']:
    g = m.vertex_groups.get(f"DEF-foot.{SIDE}")
    if g is None:
        continue
    n = sum(1 for v in m.data.vertices if any(x.group == g.index and x.weight > 0 for x in v.groups))
    if best is None or n > best[1]:
        best = (m, n, g.index)
if best is None:
    print("FOOTCLAIM", json.dumps({"error": "NO_FOOT_GROUP"}, ensure_ascii=False))
    sys.exit(2)
mesh, n_cand, fi = best
names = group_name_map(mesh)
mw = mesh.matrix_world
changed = 0
w_before_max = 0.0
for v in mesh.data.vertices:
    zw = (mz.inverted() @ (mw @ v.co)).z * 1000.0
    if zw > ankle * 1000.0 + BAND:
        continue
    cur = {x.group: x.weight for x in v.groups if x.weight > 0}
    wf = cur.get(fi, 0.0)
    if wf <= 0:
        continue
    w_before_max = max(w_before_max, wf)
    if wf >= FLOOR:
        continue
    others = sum(w for g, w in cur.items() if g != fi)
    newf = FLOOR
    if others > 1e-6:
        scale = (1.0 - newf) / others
        for g, w in cur.items():
            if g == fi:
                continue
            mesh.vertex_groups[g].add([v.index], w * scale, 'REPLACE')
    else:
        newf = 1.0
    mesh.vertex_groups[fi].add([v.index], newf, 'REPLACE')
    s = sum(newf if g == fi else w * ((1.0 - newf) / others if others > 1e-6 else 0.0)
            for g, w in cur.items())
    if s > 1e-9:
        for g in cur:
            mesh.vertex_groups[g].add([v.index],
                                      (newf if g == fi else cur[g] * ((1.0 - newf) / others)) / s, 'REPLACE')
    changed += 1

w_after_max = 0.0
for v in mesh.data.vertices:
    for x in v.groups:
        if x.group == fi:
            w_after_max = max(w_after_max, x.weight)
rec = {"file": SRC.split("/")[-1], "side": SIDE, "mesh": mesh.name,
       "ankle_z_mm": round(ankle * 1000.0, 1), "candidates": n_cand,
       "changed_verts": changed, "foot_max_before": round(w_before_max, 3),
       "foot_max_after": round(w_after_max, 3), "floor": FLOOR}
print("FOOTCLAIM", json.dumps(rec, ensure_ascii=False))
if REPORT:
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False, indent=1))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
if changed == 0 or w_after_max < FLOOR - 1e-3:
    sys.exit(3)
