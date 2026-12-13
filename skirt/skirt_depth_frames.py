"""逐帧穿深与超阈点数（与求解器同口径），用于跨版本全帧回归。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_depth_frames.py -- <tag> [THRESH=1.0]

输出: /tmp/dep_<tag>.txt（"DEP f depth n"）与 dep_<tag>.json
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")

from skirt_pen_fix_lib import CAND, CHAIN, SKIRT_OBJS, arm, depths, snap  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402

TAG = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "x"
TH = 1.0
sc = bpy.context.scene

# 量不到就别跑：否则 60 帧 "0.000 0" 会被读成"零穿深、全帧通过"
_ok, _why = measure_guard([pb.name for pb in CHAIN], [len(c) for _, c in CAND])
if not _ok:
    print(
        "NO_MEASURE reason=%s arm=%s n_bones=%d n_skirts=%d skirt_names=%s"
        % (_why, arm.name, len(arm.pose.bones), len(SKIRT_OBJS), [o.name for o in SKIRT_OBJS])
    )
    sys.exit(2)
rows = []
for f in range(1, 61):
    sc.frame_set(f)
    skirt, legs = snap()
    ds = depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > TH).sum()) for d in ds)
    rows.append({"f": f, "depth": round(float(mx), 3), "n": int(n)})
    print("DEP %d %.3f %d" % (f, mx, n))
json.dump(rows, open("dep_%s.json" % TAG, "w"), indent=1)
print("DEPJSON dep_%s.json" % TAG)
