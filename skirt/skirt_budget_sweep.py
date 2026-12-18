"""预算投影：把"无约束迭代解"按位移预算逐帧缩回（slerp 插值），产出 (Δdisp, 穿透) 逐帧 Pareto。

起因：v1.2 → iter1/iter2 的穿透改善是用布面推出换来的（Δdisp 相对 v1.1 由 9.2 → 17.7 → 26.2mm）。
做法：以 v1.2 为基准、iter 解为目标，逐帧求 s∈[0,1] 的网格点，记 (Δdisp, depth, n)，
      再按给定 cap 选每帧最大可行 s（位移预算内的最强穿透）。

用法:
  blender -b <v1.2.blend> --factory-startup -P skirt/skirt_budget_sweep.py -- \
      <target_keys.json> <base.npz> <out_prefix> <F0> <F1> <caps:12,14,18> [GRID]

输出：<out_prefix>.json（逐帧 Pareto 网格）、<out_prefix>_cap<cap>.blend
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json, write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from skirt_pen_fix_lib import depths, measure as _measure, snap  # noqa: E402

A = sys.argv[sys.argv.index("--") + 1:]
TGT_JSON, BASE_NPZ, PREFIX = A[0], A[1], A[2]
F0, F1 = int(A[3]), int(A[4])
CAPS = [float(x) for x in A[5].split(",")]
GRID = float(A[6]) if len(A) > 6 else 0.1

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene
BONES = ["SKIRT-%d-%d" % (k, j) for k in range(8) for j in range(3)]
BONES = [b for b in BONES if b in arm.pose.bones]
TGT = read_json(TGT_JSON)
_base = np.load(BASE_NPZ)
SKOBJ = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]


def measure():
    # 计数线与 body 共享一份实现（2026-12-14）：原来三处各抄一遍，1.0mm 是谁的默认没人说得清
    return _measure(1.0)


def ddisp():
    dg = bpy.context.evaluated_depsgraph_get()
    dmax = 0.0
    for n in SKOBJ:
        k = "%s_%d" % (n, sc.frame_current)
        if k not in _base:
            continue
        ev = bpy.data.objects[n].evaluated_get(dg)
        me = ev.data
        mw = ev.matrix_world
        M = np.array(mw.to_3x3())
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        P = co.reshape(-1, 3) @ M.T + np.array(mw.translation)
        dmax = max(dmax, float(np.linalg.norm(P - _base[k], axis=1).max()))
    return dmax * 1000.0


def base_pose(f):
    sc.frame_set(f)
    return {b: (arm.pose.bones[b].rotation_quaternion.copy(), arm.pose.bones[b].location.copy()) for b in BONES}


def tgt_pose(f):
    d = TGT.get(str(f)) or {}
    out = {}
    for b in BONES:
        v = d.get(b)
        if v is None:
            out[b] = None
        else:
            out[b] = (Quaternion(v["q"]), Vector(v["l"]))
    return out


def apply(f, bp, tp, s):
    sc.frame_set(f)
    for b in BONES:
        q0, l0 = bp[b]
        if tp.get(b) is None or s <= 0:
            arm.pose.bones[b].rotation_quaternion = q0.copy()
            arm.pose.bones[b].location = l0.copy()
        else:
            q1, l1 = tp[b]
            arm.pose.bones[b].rotation_quaternion = q0.slerp(q1, s)
            arm.pose.bones[b].location = l0.lerp(l1, s)


rows = []
for f in range(F0, F1 + 1):
    bp, tp = base_pose(f), tgt_pose(f)
    if tp is None or all(tp.get(b) is None for b in BONES):
        print("BSW f%02d no-target" % f, flush=True)
        continue
    grid = [round(i * GRID, 3) for i in range(int(round(1.0 / GRID)) + 1)]
    pts = []
    for s in grid:
        apply(f, bp, tp, s)
        d, n = measure()
        dd = ddisp()
        pts.append(dict(s=s, depth=round(d, 3), n=n, ddisp=round(dd, 2)))
        print("BSW f%02d s=%.2f depth=%6.2f n=%-3d ddisp=%6.2f" % (f, s, d, n, dd), flush=True)
    # 单调细化：在最大可行 s 附近再取细网格
    for cap in CAPS:
        feas = [p["s"] for p in pts if p["ddisp"] <= cap]
        s0 = max(feas) if feas else 0.0
        if 0 < s0 < 1:
            for s in [round(s0 + k * 0.02, 3) for k in (1, 2, 3, 4, 5)]:
                if s > 1:
                    break
                apply(f, bp, tp, s)
                d, n = measure()
                dd = ddisp()
                pts.append(dict(s=s, depth=round(d, 3), n=n, ddisp=round(dd, 2)))
    pts.sort(key=lambda p: p["s"])
    rows.append(dict(f=f, pts=pts))

write_json(PREFIX + ".json", rows, indent=1, ensure_ascii=True)
print("BSW_JSON", PREFIX + ".json", flush=True)

for cap in CAPS:
    chosen = {}
    for r in rows:
        f = r["f"]
        feas = [p for p in r["pts"] if p["ddisp"] <= cap]
        chosen[f] = max(feas, key=lambda p: p["s"]) if feas else r["pts"][0]
    bp_cache = {}
    for f in chosen:
        bp_cache[f] = base_pose(f)
    for f in chosen:
        p = chosen[f]
        apply(f, bp_cache[f], tgt_pose(f), p["s"])
        for b in BONES:
            arm.pose.bones[b].keyframe_insert("rotation_quaternion", frame=f)
            arm.pose.bones[b].keyframe_insert("location", frame=f)
    out = "%s_cap%g.blend" % (PREFIX, cap)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("BSW_CAP %g -> %s  mean_s=%.2f" % (cap, out, sum(c["s"] for c in chosen.values()) / len(chosen)), flush=True)
