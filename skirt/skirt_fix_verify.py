"""skirt_fix_verify.py — 烘焙件的独立验收：逐帧穿深 / 撕边 / 位移

    blender -b <baked.blend> --factory-startup -P skirt/skirt_fix_verify.py -- <tag> \
        [--objs cloth_long,cloth_top] [--legs leg_L,leg_R] [--legbones DEF-thigh.L,...]

输出：
  VERIFY <tag> max=<mm>@f<n> n=<count> edges150=<count> stretch=<max> disp=<mm>
  JSON 落盘：<blend 同目录>/verify_<tag>.json
"""
import json
import os
import sys

import addon_utils
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from skirt_name_override import apply as apply_names, parse_argv, split_names  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS, _tag, KV = parse_argv(ARGV)
TAG = _tag or os.environ.get("TAG", "x")
THRESH = float(KV.get("THRESH", os.environ.get("THRESH", "1.0")))

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)

import skirt_pen_fix_lib as L  # noqa: E402  （不主动清动画，所以能读到烘焙 action）
from proc_io import write_json  # noqa: E402

if OPTS["--objs"]:
    apply_names(L, bpy, *split_names(OPTS))

sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, 60

REST_E = None
rows = []
for f in range(1, 61):
    sc.frame_set(f)
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > THRESH).sum()) for d in ds)
    # 边应变（以第 1 帧为基准）
    E = []
    mx_s = 1.0
    n15 = 0
    disp = 0.0
    for k, (ob, _) in enumerate(L.CAND):
        V = skirt[k]
        if f == 1:
            E.append(np.array([V[i] for i in range(len(V))]))
            continue
        d = np.linalg.norm(V - REST_E[k], axis=1).max() if REST_E else 0.0
        disp = max(disp, float(d))
    if f == 1:
        REST_E = [s.copy() for s in skirt]
        # 预先算边表（用原始网格）
        EIDX = []
        for ob, _ in L.CAND:
            EIDX.append(np.array([list(e.vertices) for e in ob.data.edges], dtype=np.int64))
    else:
        for k, _ in enumerate(L.CAND):
            V = skirt[k]
            e = EIDX[k]
            l0 = np.linalg.norm(REST_E[k][e[:, 0]] - REST_E[k][e[:, 1]], axis=1)
            l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
            ok = l0 > 1e-6
            r = np.where(ok, l1 / np.maximum(l0, 1e-6), 1.0)
            mx_s = max(mx_s, float(r.max()))
            n15 += int((r > 1.5).sum())
            disp = max(disp, float(np.linalg.norm(V - REST_E[k], axis=1).max()))
    rows.append(dict(f=f, max_mm=round(mx, 3), n=n, stretch=round(mx_s, 3), edges150=n15, disp_mm=round(disp * 1000, 2)))

pk = max(rows, key=lambda r: r["max_mm"])
print("VERIFY %s max=%.2fmm@f%d n_peak=%d  edges150_max=%d stretch_max=%.2fx disp_max=%.1fmm  frames_over=%d"
      % (TAG, pk["max_mm"], pk["f"], pk["n"],
         max(r["edges150"] for r in rows), max(r["stretch"] for r in rows),
         max(r["disp_mm"] for r in rows),
         sum(1 for r in rows if r["max_mm"] > L.PEN_GATE.max_mm)), flush=True)
print("VERIFY_TOTAL n_sum=%d" % sum(r["n"] for r in rows), flush=True)

out = os.path.join(os.path.dirname(bpy.data.filepath), "verify_%s.json" % TAG)
write_json(out, rows, indent=1)
print("VERIFY_JSON", out, flush=True)
