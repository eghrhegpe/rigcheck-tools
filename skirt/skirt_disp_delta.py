"""跨版本局部位移：候选件 vs 基线件的裙顶点位移（相对基线，不是相对 rest）。

用法: blender -b <blend> --factory-startup -P skirt/skirt_disp_delta.py -- <base.npz> <tag> [frames]

输出 DISPDELTA <tag> f=<n> dmax=<mm> n3=<count>   与 JSON dispdelta_<tag>.json
dmax = max_f |p_f - p_base_f|（裙两件合并）；n3 = 位移 >3mm 的顶点数（"被推出了多少布"）。
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np

A = sys.argv[sys.argv.index("--") + 1:]
BASE_NPZ, TAG = A[0], A[1]
FR = [int(x) for x in A[2].split(",")] if len(A) > 2 and A[2] else list(range(1, 61))
OBJS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
base = np.load(BASE_NPZ)


def coords(f):
    bpy.context.scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for n in OBJS:
        ev = bpy.data.objects[n].evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        M = np.array(mw.to_3x3())
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        out[n] = co.reshape(-1, 3) @ M.T + np.array(mw.translation)
        ev.to_mesh_clear()
    return out


rows = []
for f in FR:
    key = "%s_%d" % (OBJS[0], f)
    if key not in base:
        continue
    cur = coords(f)
    dmax, n3 = 0.0, 0
    for n in OBJS:
        if "%s_%d" % (n, f) not in base:
            continue
        d = np.linalg.norm(cur[n] - base["%s_%d" % (n, f)], axis=1)
        dmax = max(dmax, float(d.max()))
        n3 += int((d > 0.003).sum())
    rows.append(dict(f=f, dmax_mm=round(dmax * 1000, 2), n_over_3mm=n3))
    print("DISPDELTA %s f=%02d dmax=%.2fmm n3=%d" % (TAG, f, dmax * 1000, n3), flush=True)

mx = max(rows, key=lambda r: r["dmax_mm"]) if rows else dict(f=0, dmax_mm=0.0, n_over_3mm=0)
print("DISPDELTA_PEAK %s f=%d dmax=%.2fmm n3=%d" % (TAG, mx["f"], mx["dmax_mm"], mx["n_over_3mm"]), flush=True)
out = os.path.join(os.path.dirname(bpy.data.filepath), "dispdelta_%s.json" % TAG)
write_json(out, rows, indent=1, ensure_ascii=True)
print("DISPDELTA_JSON", out)
