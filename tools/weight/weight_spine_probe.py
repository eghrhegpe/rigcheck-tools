# -*- coding: utf-8 -*-
"""weight_spine_probe.py — 躯干骨对硬切的只读定位（先不动权重）

mesh_struct 的 hard_pairs 只给骨对和条数，看不出这 703 条落在哪。
本脚本把指定骨对（默认 spine.005|spine.006）的硬切边逐条取坐标、壳号、边长、两端权重，
并给出 z 带分布与「是不是一圈环线」的判据（同 z 带内 x 跨度 vs y 跨度）。

用法：blender -b --factory-startup -P tools/weight/weight_spine_probe.py -- <blend> [--pair A|B] [--top 10] [--json out]
"""
import bpy
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core import topo  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

argv = _argv()
SRC = argv[0]
PAIR = "spine.005|spine.006"
TOPN, OUT = 12, None
for i, a in enumerate(argv):
    if a == "--pair" and i + 1 < len(argv):
        PAIR = argv[i + 1]
    if a == "--top" and i + 1 < len(argv):
        TOPN = int(argv[i + 1])
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]

bpy.ops.wm.open_mainfile(filepath=SRC)
ob = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
me = ob.data
nv = len(me.vertices)
co = rest_world_array(ob)
E = mesh_edges(me)
faces = [tuple(p.vertices) for p in me.polygons]
labels, sizes = topo.components(nv, E)
gidx = group_name_map(ob)


def wd(vi):
    return {gidx[g.group]: g.weight for g in me.vertices[vi].groups if g.weight > 1e-4}


def topn(vi):
    w = wd(vi)
    return (max(w, key=w.get), w[max(w, key=w.get)]) if w else ("-", 0.0)


A, B = [x.strip() for x in PAIR.split("|")]
z = co[:, 2]
rows = []
for a, b in E:
    ta, wa = topn(int(a))
    tb, wb = topn(int(b))
    if not ((ta.endswith(A) and tb.endswith(B)) or (ta.endswith(B) and tb.endswith(A))):
        continue
    L = np.linalg.norm(co[a] - co[b]) * 1000
    mid = (co[a] + co[b]) / 2 * 1000
    rows.append(dict(a=int(a), b=int(b), L=round(float(L), 2),
                     mid=[round(float(x), 1) for x in mid],
                     shell=int(labels[int(a)]), same_shell=bool(labels[int(a)] == labels[int(b)]),
                     wa=round(wa, 2), wb=round(wb, 2),
                     za=round(float(co[int(a), 2]) * 1000, 1), zb=round(float(co[int(b), 2]) * 1000, 1)))

H = float(z.max() - z.min())
zmin = float(z.min())
zr = np.array([r["mid"][2] / 1000 for r in rows])
xr = np.array([r["mid"][0] for r in rows])
yr = np.array([r["mid"][1] for r in rows])
Lr = np.array([r["L"] for r in rows])
res = dict(file=SRC.split("/")[-1], pair=PAIR, n=len(rows),
           z_frac={"p10": round(float((np.percentile(zr, 10) - zmin) / H), 3),
                   "p50": round(float((np.percentile(zr, 50) - zmin) / H), 3),
                   "p90": round(float((np.percentile(zr, 90) - zmin) / H), 3)},
           z_mm={"min": round(float(zr.min() * 1000), 1), "max": round(float(zr.max() * 1000), 1)},
           x_mm={"min": round(float(xr.min()), 1), "max": round(float(xr.max()), 1)},
           y_mm={"min": round(float(yr.min()), 1), "max": round(float(yr.max()), 1)},
           L_mm={"p10": round(float(np.percentile(Lr, 10)), 2), "p50": round(float(np.percentile(Lr, 50)), 2),
                 "p90": round(float(np.percentile(Lr, 90)), 2)},
           shells=sorted(set(r["shell"] for r in rows)),
           cross_shell=int(sum(1 for r in rows if not r["same_shell"])),
           worst=sorted(rows, key=lambda r: r["L"])[:TOPN])
print("SPINE " + json.dumps(res, ensure_ascii=False))
