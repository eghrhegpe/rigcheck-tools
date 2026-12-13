"""逐帧穿深与超阈点数（与求解器同口径），用于跨版本全帧回归。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_depth_frames.py -- <tag> [THRESH=1.0] \
      [--objs cloth_long,cloth_top] [--legs leg_L,leg_R] [--legbones DEF-thigh.L,DEF-shin.L,...]

默认沿用 skirt_pen_fix_lib 里写死的 tripo_part_7/4（裙）、tripo_part_1/2（腿）、L_Thigh*（腿骨）。
对象名/骨名对不上时由 skirt_guard 报 NO_MEASURE 并 exit 2，不输出 60 行 0.000。
传 --objs/--legs/--legbones 时按显式名字重建候选集（见 skirt_name_override.py）。

输出: /tmp/dep_<tag>.txt（"DEP f depth n"）与 dep_<tag>.json
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS = {"--objs": None, "--legs": None, "--legbones": None}
TAG = "x"
TH = 1.0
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

sc = bpy.context.scene

# 量不到就别跑：否则 60 帧 "0.000 0" 会被读成"零穿深、全帧通过"
_ok, _why = measure_guard(chain, cand)
if not _ok:
    print(
        "NO_MEASURE reason=%s arm=%s n_bones=%d n_skirts=%d skirt_names=%s"
        % (_why, L.arm.name, len(L.arm.pose.bones), len(L.SKIRT_OBJS), [o.name for o in L.SKIRT_OBJS])
    )
    sys.exit(2)
rows = []
for f in range(1, 61):
    sc.frame_set(f)
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > TH).sum()) for d in ds)
    rows.append({"f": f, "depth": round(float(mx), 3), "n": int(n)})
    print("DEP %d %.3f %d" % (f, mx, n))
json.dump(rows, open("dep_%s.json" % TAG, "w"), indent=1)
print("DEPJSON dep_%s.json" % TAG)
