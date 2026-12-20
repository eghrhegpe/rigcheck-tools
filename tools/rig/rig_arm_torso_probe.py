# -*- coding: utf-8 -*-
"""rig_arm_torso_probe.py — 臂×躯干硬切边的只读定位：判「肩关节一圈」还是「腋窝一条」

§65 的最差边是 upper_arm|spine.005、shoulder|spine.005，落在 0.82H。本脚本把
z 带内所有「一端臂骨、一端躯干骨」且 wjump>0.9 的边拉全，给出：
  · 骨对分解、左右侧计数（对称性）
  · 空间跨度（x/y/z 的 min-max 与分位）
  · 形状判据：xz 投影的「环长/厚度」比——环长/厚度 >3 判一圈，否则判一条
  · 逐边坐标导出 npz 供画图

用法：blender -b --factory-startup -P tools/rig/rig_arm_torso_probe.py -- <blend>
      [--zlo 0.78] [--zhi 0.88] [--json out] [--npz out]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402

from core.weight import group_name_map  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
import riglib
import bpy
import json
import sys
from pathlib import Path

import numpy as np

from core import topo  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402

argv = _argv()
SRC = argv[0]
ZLO, ZHI, OUT, NPZ = 0.78, 0.88, None, None
for i, a in enumerate(argv):
    if a == "--zlo" and i + 1 < len(argv):
        ZLO = float(argv[i + 1])
    if a == "--zhi" and i + 1 < len(argv):
        ZHI = float(argv[i + 1])
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]
    if a == "--npz" and i + 1 < len(argv):
        NPZ = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = riglib.pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
me = ob.data
nv = len(me.vertices)
co = rest_world_array(ob)
E = mesh_edges(me)
labels, sizes = topo.components(nv, E)
gidx = group_name_map(ob)

ARM = ("shoulder", "upper_arm", "forearm", "hand", "palm", "f_index", "thumb")
TORSO = ("spine", "pelvis", "breast", "torso", "hips", "chest")


def wd(vi):
    return {gidx[g.group]: g.weight for g in me.vertices[vi].groups if g.weight > 1e-4}


def topn(vi):
    return riglib.topn_weight(wd(vi), vi)


def cls(n):
    if any(k in n for k in ARM):
        return "arm"
    if any(k in n for k in TORSO):
        return "torso"
    return None


z = co[:, 2]
zmin = float(z.min())
H = float(z.max() - zmin)
zlo, zhi = zmin + ZLO * H, zmin + ZHI * H

rows = []
for a, b in E:
    mz = (z[a] + z[b]) / 2
    if not (zlo <= mz <= zhi):
        continue
    ta, _ = topn(int(a))
    tb, _ = topn(int(b))
    ca, cb = cls(ta), cls(tb)
    if not ca or not cb or ca == cb:
        continue
    if topo.wjump(wd(int(a)), wd(int(b))) <= 0.9:
        continue
    mid = (co[a] + co[b]) / 2
    rows.append(dict(a=int(a), b=int(b), ta=ta, tb=tb, ca=ca,
                     mid=[float(x) for x in mid],
                     L=float(np.linalg.norm(co[a] - co[b]) * 1000),
                     shell=int(labels[int(a)]), same_shell=bool(labels[int(a)] == labels[int(b)])))

if not rows:
    print("ARM 空：该 z 带内没有臂×躯干硬切边")
    raise SystemExit(0)

M = np.array([r["mid"] for r in rows])
pair = {}
side = {"L": 0, "R": 0, "?": 0}
for r in rows:
    k = "|".join(sorted((r["ta"], r["tb"])))
    pair[k] = pair.get(k, 0) + 1
    s = "L" if (r["ta"].endswith(".L") or r["tb"].endswith(".L")) else (
        "R" if (r["ta"].endswith(".R") or r["tb"].endswith(".R")) else "?")
    side[s] += 1

# 形状判据：在 xz 平面把边点按 x 排序，看 x 跨度 / z 跨度
sx = float(M[:, 0].max() - M[:, 0].min())
sz = float(M[:, 2].max() - M[:, 2].min())
sy = float(M[:, 1].max() - M[:, 1].min())
shape = "ring" if (max(sx, sy) / max(sz, 1e-6)) > 3.0 else "strip"

res = dict(file=SRC.split("/")[-1], band=[ZLO, ZHI], n=len(rows),
           band_mm=[round(zlo * 1000, 1), round(zhi * 1000, 1)],
           sides=side, cross_shell=int(sum(1 for r in rows if not r["same_shell"])),
           shells=sorted(set(r["shell"] for r in rows)),
           span_mm=dict(x=round(sx * 1000, 1), y=round(sy * 1000, 1), z=round(sz * 1000, 1)),
           span_frac=dict(x=round(sx / H, 3), y=round(sy / H, 3), z=round(sz / H, 3)),
           shape=shape,
           pairs=dict(sorted(pair.items(), key=lambda t: -t[1])[:8]),
           L_mm=dict(p10=round(float(np.percentile([r["L"] for r in rows], 10)), 2),
                     p50=round(float(np.percentile([r["L"] for r in rows], 50)), 2)),
           mid_mm=dict(x=[round(float(M[:, 0].min() * 1000), 1), round(float(M[:, 0].max() * 1000), 1)],
                       y=[round(float(M[:, 1].min() * 1000), 1), round(float(M[:, 1].max() * 1000), 1)],
                       z=[round(float(M[:, 2].min() * 1000), 1), round(float(M[:, 2].max() * 1000), 1)]))
print("ARM " + json.dumps(res, ensure_ascii=False))
if OUT:
    Path(OUT).parent.mkdir(parents=True, exist_ok=True)
    write_json(Path(OUT), res, indent=1)
if NPZ:
    np.savez(NPZ, mids=M, L=np.array([r["L"] for r in rows]),
             ca=np.array([r["ca"] for r in rows], dtype=object),
             co=co, zband=np.array([zlo, zhi]))
