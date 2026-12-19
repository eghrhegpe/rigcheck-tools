"""pen_exact.py — 用 DUMP_GEOM 的原始几何离线做精确测量（模拟与测量解耦）

    blender -b --factory-startup -P pen_exact.py -- <outdir> [STEP]

为什么存在：VRM 弹簧有状态，测量中回跳旧帧会拿到废状态（REFINE 曾因此全 0）。
所以模拟只跑一遍、只落盘「每帧裙顶点 + 每帧腿原始几何 + 每帧髋平面」，
闭合化与穿深在这里重做：可全量、可复跑、与弹簧实现无关。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core.cli import payload as _argv  # noqa: E402
import json
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from proc_io import write_json  # noqa: E402

argv = _argv()
outd = argv[0]
step = int(argv[1]) if len(argv) > 1 else 1
weld = float(os.environ.get("WELD", "5e-5"))

z = np.load(os.path.join(outd, "geom.npz"), allow_pickle=True)
V = z["V"]
F, N, _ = V.shape
names = [k for k in z.files if k.startswith("legV")]
legV = [z[k] for k in names]
legF = [z[k.replace("legV", "legF")] for k in names]
plane = z["plane"]          # (F, L, 2, 3): h, d
print("EXACT frames=%d skirt_verts=%d step=%d legs=%d weld=%g" % (F, N, step, len(legV), weld))


def closed_tree(vi, fi, h, d):
    me = bpy.data.meshes.new("tmp")
    me.from_pydata([tuple(x) for x in vi], [], [list(map(int, t)) for t in fi])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    hv, dv = Vector(tuple(h)), Vector(tuple(d))
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co - hv).dot(dv) < 0], context="VERTS")
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.faces.ensure_lookup_table()
    VV = [v.co.copy() for v in bm.verts]
    FF = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    bpy.data.meshes.remove(me)
    return BVHTree.FromPolygons(VV, FF, all_triangles=False)


def depth(trees, p):
    votes = 0
    for dv in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        d = Vector(dv)
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for t in trees:
                hh = t.ray_cast(o + d * cur, d, 60.0 - cur)
                if hh[0] is not None and (best is None or hh[3] < best[3]):
                    best = hh
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < 1.5:
        return 0.0
    dep = None
    for t in trees:
        hh = t.find_nearest(Vector(p))
        if hh[3] is not None:
            dep = hh[3] if dep is None else min(dep, hh[3])
    return dep or 0.0


curve, best = [], (0, 0.0, 0)
for f in range(F):
    trees = [closed_tree(legV[i][f], legF[i], plane[f][i][0], plane[f][i][1]) for i in range(len(legV))]
    d = np.zeros(N)
    for i in range(0, N, step):
        d[i] = depth(trees, V[f][i]) * 1000.0
    rec = {"f": f + 1, "n": int((d > 2.0).sum()), "max_mm": round(float(d.max()), 2)}
    curve.append(rec)
    if rec["max_mm"] > best[1]:
        best = (f + 1, rec["max_mm"], rec["n"])
    if f % 10 == 0:
        print("EXACT f=%d n=%d max=%.1f" % (f + 1, rec["n"], rec["max_mm"]))

ramp, hold = int(z["ramp"][0]), int(z["hold"][0])
for nm, a, b in (("抬腿", 12, 12 + ramp), ("保持", 12 + ramp, 12 + ramp + hold), ("回落", 12 + ramp + hold, F)):
    rs = [c for c in curve if a <= c["f"] <= b]
    if rs:
        act = [c for c in rs if c["n"] > 0]
        print("EXACT_SEG %s f%d-%d peak=%.2fmm n_max=%d 宽度=%d/%d Σn=%d"
              % (nm, a, b, max(c["max_mm"] for c in rs), max(c["n"] for c in rs),
                 len(act), len(rs), sum(c["n"] for c in rs)))
print("EXACT_PEAK f=%d max=%.2fmm n=%d deg=%.0f" % (best[0], best[1], best[2], float(z["deg"][0])))
write_json(
    os.path.join(outd, "exact.json"),
    {'deg': float(z['deg'][0]), 'step': step, 'peak': {'f': best[0], 'max_mm': best[1], 'n': best[2]}, 'curve': curve},
    indent=1,
)
