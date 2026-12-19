# -*- coding: utf-8 -*-
"""bone_fit.py — 顶点到其主骨骨段的距离（静态错配，不需要 pose/IK）

回答"骨架放对了没有"：顶点权重主骨在哪，顶点就在哪；距离大即权重带跨空隙。
不依赖 pose 求值、不受约束与 NLA 干扰。

用法：blender -b --factory-startup -P bone_fit.py -- <blend> [--json out.json]
输出：BONEFIT {json}：按骨族（thigh/shin/foot）统计 p50/p90/p99/max，单位 mm
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import bpy
import sys
import json
import numpy as np
from core.scene_boot import pick_largest_armature  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if not argv:
    print("用法：blender -b --factory-startup -P bone_fit.py -- <blend> [--json out.json]")
    raise SystemExit(2)
SRC = argv[0]
OUT = argv[argv.index("--json") + 1] if "--json" in argv else None

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = pick_largest_armature()
from riglib import mesh_children
cand = mesh_children(arm)          # 只认绑到这具骨架的网格（原来不看 modifier 指向谁）
if not cand:
    _m = pick_largest_skinned_mesh()
    cand = [_m] if _m is not None else []
ob = max(cand, key=lambda o: len(o.data.vertices)) if cand else None
if ob is None:
    print("BONEFIT_NO_MESH")
    raise SystemExit(2)
MW = arm.matrix_world
b = {x.name: x for x in arm.data.bones}
segs = {}
for n, bb in b.items():
    h = np.array((MW @ bb.head_local)[:]); t = np.array((MW @ bb.tail_local)[:])
    segs[n] = (h, t, np.linalg.norm(t - h))
names = [g.name for g in ob.vertex_groups]
co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])


def segd(p, a, bb):
    ab = bb - a
    tt = np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9), 0, 1)
    return np.linalg.norm(p - (a + tt * ab))


groups = {"thigh": [], "shin": [], "foot": []}
for i, v in enumerate(ob.data.vertices):
    bn, bw = None, 0.0
    for g in v.groups:
        nm = names[g.group]
        # 2026-12-19 修：只在**骨架里真有的骨**组里选主导。选区记录组（SEL_*，权重也常是 1.0）
        # 原来会抢走主导权，然后因不在 segs 里被整个跳过，顶点从统计里消失。
        if nm in segs and g.weight > bw:
            bw, bn = g.weight, nm
    if not bn:
        continue
    fam = None
    for k in ("thigh", "shin", "calf", "foot", "toe"):
        if k in bn:
            fam = "thigh" if k == "thigh" else ("shin" if k in ("shin", "calf") else "foot")
            break
    if not fam:
        continue
    a, bb, ln = segs[bn]
    groups[fam].append(segd(co[i], a, bb) * 1000.0)

res = {"src": SRC.split("/")[-1]}
for k, arr in groups.items():
    if not arr:
        continue
    a = np.array(arr)
    res[k] = dict(n=int(len(a)), p50=round(float(np.percentile(a, 50)), 1),
                  p90=round(float(np.percentile(a, 90)), 1),
                  p99=round(float(np.percentile(a, 99)), 1),
                  max=round(float(a.max()), 1))
print("BONEFIT " + json.dumps(res, ensure_ascii=False))
if OUT:
    write_json(OUT, res, indent=1)
