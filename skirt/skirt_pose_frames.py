"""逐帧穿深基线：脚本驱动单腿摆动，不依赖 action（求解期的同款做法）。

用途：在没有动画的求解工作件上跑「原网格、无修复、有姿态」的逐帧穿深曲线，
作为跨版本（_skirt / _v2_skirt / _mb_skirt …）对照的同一把尺。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_pose_frames.py -- <tag> \
      [--objs cloth_long] [--legs leg_L,leg_R] [--legbones DEF-thigh.L,DEF-shin.L,...] \
      [--bone DEF-thigh.L] [--angle 45]

输出: DEP f depth n（60 帧）+ dep_<tag>.json
"""
import json
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS = {"--objs": None, "--legs": None, "--legbones": None, "--bone": None, "--angle": None}
TAG = "x"
TH = 1.0
BONE = "DEF-thigh.L"
ANGLE = 45.0
_i = 0
while _i < len(ARGV):
    a = ARGV[_i]
    if a in OPTS and _i + 1 < len(ARGV):
        OPTS[a] = ARGV[_i + 1]
        _i += 2
        continue
    if a.startswith("THRESH="):
        TH = float(a.split("=", 1)[1])
    elif not a.startswith("--"):
        TAG = a
    _i += 1
if OPTS["--bone"]:
    BONE = OPTS["--bone"]
if OPTS["--angle"]:
    ANGLE = float(OPTS["--angle"])

if OPTS["--objs"]:
    chain, cand = apply_names(
        L, bpy,
        [x for x in OPTS["--objs"].split(",") if x],
        [x for x in (OPTS["--legs"] or "").split(",") if x],
        [x for x in (OPTS["--legbones"] or "").split(",") if x] or None,
    )
else:
    chain = [pb.name for pb in L.CHAIN]
    cand = [len(c) for _, c in L.CAND]

_ok, _why = measure_guard(chain, cand)
if not _ok:
    print("NO_MEASURE reason=%s arm=%s n_bones=%d" % (_why, L.arm.name, len(L.arm.pose.bones)))
    sys.exit(2)

pb = L.arm.pose.bones[BONE]
pb.rotation_mode = "QUATERNION"
_M = (L.arm.matrix_world @ L.arm.data.bones[BONE].matrix_local).to_3x3()
HIP_AX = (_M.inverted() @ Vector((0, -1, 0))).normalized()

KEYS = [(1, 0.0), (12, 0.0), (34, ANGLE), (52, ANGLE), (60, 0.0)]


def angle_at(f):
    for (f0, a0), (f1, a1) in zip(KEYS, KEYS[1:]):
        if f0 <= f <= f1:
            return a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
    return KEYS[-1][1]


rows = []
for f in range(1, 61):
    pb.rotation_quaternion = Quaternion(HIP_AX, math.radians(angle_at(f)))
    bpy.context.view_layer.update()
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > TH).sum()) for d in ds)
    rows.append({"f": f, "depth": round(float(mx), 3), "n": int(n)})
    print("DEP %d %.3f %d" % (f, mx, n))
json.dump(rows, open("dep_%s.json" % TAG, "w"), indent=1)
print("DEPJSON dep_%s.json" % TAG)
print("PEAK max=%.2fmm f=%d" % (max(r["depth"] for r in rows), max(rows, key=lambda r: r["depth"])["f"]))
