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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names, parse_argv, split_names  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402
from core.dep_meta import rest_and_edge_hashes, write_dep  # noqa: E402  （2026-12-20 下沉 core）

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS, _tag, KV = parse_argv(ARGV)
TAG = _tag or "x"
TH = float(KV.get("THRESH", 1.0))

if OPTS["--objs"]:
    _sk, _lg, _lb = split_names(OPTS)
    chain, cand = apply_names(L, bpy, _sk, _lg, _lb or None)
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
_rest_sha, _edge_sha = rest_and_edge_hashes(L.SKIRT_OBJS, L.arm)
write_dep(
    rows, "dep_%s.json" % TAG,
    rest_sha=_rest_sha, edge_set_sha=_edge_sha, unit="mm",
    stat={"frames": len(rows), "nonzero_frames": sum(1 for r in rows if r["n"] > 0),
          "depth_max": max(r["depth"] for r in rows), "threshold_mm": TH},
    sample={"frames": [1, 60], "stride": 1, "space": "object_local",
            "condition": {"kind": "rest_pose_static"}},
)
print("DEPJSON dep_%s.json (+meta rest=%s edge=%s)" % (TAG, _rest_sha[:12], _edge_sha[:12]))
