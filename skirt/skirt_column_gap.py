"""skirt_column_gap.py — 穿透点落在「裙骨列上」还是「列间的缝里」

    blender -b --factory-startup -P skirt/skirt_column_gap.py -- <blend> \
        [--bone DEF-thigh.R] [--axis lat] [--angle 43] [--follow static|bone_follow]

为什么要有（2026-12-14 裁决三）：跟随层解决的是「裙摆不跟腿」，列间缝解决的是
「结构覆盖」。两者必须独立验证：即使裙骨跟随正确，8 列之间仍有 45° 的缝。
本件把穿透点的方位角折算成「离最近列多少度」，直接看残余穿透是不是集中在缝里。

口径限制：
  - 方位角以 `SKIRT-ROOT` 的髋点为心、在 XY 平面上算（角色 +Z 朝上）；
  - 列的方位角取各列末层骨的 rest 位置，不随姿态变（列是骨架结构，不是网格）；
  - 只统计超过计数线（10mm）的候选裙顶点，单位度，不判合格。
"""
import argparse
import json
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import skirt_follow as F       # noqa: E402

AXES = {"world_y": (0.0, -1.0, 0.0), "lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0)}
THRESH_MM = 10.0


def _columns_azimuth(arm, prefix="SKIRT-", root="SKIRT-ROOT"):
    root_head = (arm.matrix_world @ arm.data.bones[root].matrix_local).to_translation()
    cols = {}
    for b in arm.data.bones:
        if not b.name.startswith(prefix) or b.name == root:
            continue
        parts = b.name[len(prefix):].split("-")
        if len(parts) != 2:
            continue
        cols.setdefault(int(parts[0]), []).append((int(parts[1]), b))
    out = {}
    for i, chain in cols.items():
        tip = max(chain, key=lambda x: x[0])[1]
        p = (arm.matrix_world @ tip.matrix_local).to_translation()
        out[i] = math.degrees(math.atan2(p.y - root_head.y, p.x - root_head.x)) % 360.0
    return out, root_head


def _offset(az, column_degs):
    """到最近列的角差（−22.5..22.5），正负号无意义，取绝对值用。"""
    gap = 360.0 / len(column_degs)
    best = None
    for c in column_degs:
        d = (az - c + 180.0) % 360.0 - 180.0
        if best is None or abs(d) < abs(best):
            best = d
    if best is None:
        return 0.0
    return max(-gap / 2.0, min(gap / 2.0, best))


def measure(blend, bone="DEF-thigh.R", axis="lat", angle=43.0, follow="static"):
    bpy.ops.wm.open_mainfile(filepath=blend)
    # 场景必须先开、再 import：skirt_pen_fix_lib 在 import 时就绑当前场景的 ARMATURE
    import skirt_pen_fix_lib as L
    from skirt_name_override import apply as apply_names
    apply_names(L, bpy, ["cloth_long", "cloth_top"], ["leg_L", "leg_R"],
                ["DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-toe.L",
                 "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R", "DEF-toe.R"])
    arm = L.arm
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    M = (arm.matrix_world @ arm.data.bones[bone].matrix_local).to_3x3()
    ax = (M.inverted() @ Vector(AXES[axis])).normalized()
    arm.pose.bones[bone].rotation_quaternion = Quaternion(ax, math.radians(angle))
    bpy.context.view_layer.update()
    if follow == "bone_follow":
        F.apply(arm)
        bpy.context.view_layer.update()

    cols, root_head = _columns_azimuth(arm)
    col_degs = sorted(cols.values())
    gap = 360.0 / len(col_degs)
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    names = [o.name for o in L.SKIRT_OBJS]
    d = ds[names.index("cloth_long")]
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.objects["cloth_long"].evaluated_get(dg).to_mesh()
    offsets, per_col = [], {}
    for i in range(len(d)):
        if d[i] <= THRESH_MM:
            continue
        p = arm.matrix_world @ me.vertices[i].co
        az = math.degrees(math.atan2(p.y - root_head.y, p.x - root_head.x)) % 360.0
        off = _offset(az, col_degs)
        offsets.append(off)
        idx = min(range(len(col_degs)),
                  key=lambda k: abs((az - col_degs[k] + 180) % 360 - 180))
        per_col[idx] = per_col.get(idx, 0) + 1
    n = len(offsets)
    on_col = sum(1 for o in offsets if abs(o) <= gap * 0.25)      # 列中线 ±1/4 列距
    mid = sum(1 for o in offsets if gap * 0.25 < abs(o) <= gap * 0.375)
    in_gap = sum(1 for o in offsets if abs(o) > gap * 0.375)      # 靠近缝中线（>3/8 列距）
    return {
        "asset": os.path.basename(blend), "bone": bone, "axis": axis, "angle_deg": angle,
        "follow_mode": follow,
        "column_count": len(col_degs),
        "column_azimuth_deg": [round(c, 1) for c in col_degs],
        "gap_deg": round(gap, 1),
        "points_over_10mm": n,
        "bucket": {"on_column": on_col, "between": mid, "in_gap": in_gap},
        "bucket_pct": {"on_column": round(on_col / n * 100.0, 1) if n else None,
                       "between": round(mid / n * 100.0, 1) if n else None,
                       "in_gap": round(in_gap / n * 100.0, 1) if n else None},
        "max_abs_offset_deg": round(max((abs(o) for o in offsets), default=0.0), 1),
        "points_per_column": {str(k): v for k, v in sorted(per_col.items())},
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--bone", default="DEF-thigh.R")
    ap.add_argument("--axis", default="lat", choices=list(AXES))
    ap.add_argument("--angle", type=float, default=43.0)
    ap.add_argument("--follow", default="static", choices=["static", "bone_follow"])
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = measure(a.blend, a.bone, a.axis, a.angle, a.follow)
    print("GAP " + json.dumps(res, ensure_ascii=False))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None))