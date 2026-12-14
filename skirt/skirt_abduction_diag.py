"""skirt_abduction_diag.py — 外展工况的「方向响应」诊断（34.02mm / 点数 1→29 为什么）

    blender -b --factory-startup -P skirt/skirt_abduction_diag.py -- <blend> \
        [--bone DEF-thigh.R] [--axis world_y] [--angle 50] [--follow bone_follow] [--out r.json]

为什么要有（2026-12-14 裁决 P3）：外展 severe 右接跟随之后只从 38.85 降到 34.02，点数却
1→29。要分清是「方向响应不对」还是「几何覆盖不够」，而不是先按运动类别调增益：

  ① 方向：腿末端位移方向 travel（水平），各列径向 col_dir（rest，髋点 → 该列末层），
     点积、cos² 权重、实际施加角度都列出来——符号/坐标错了这里一眼能看出来；
  ② 响应：每个列上残余点的数量与深度——「w 高但仍有深点」= 跟随到位仍压不住（几何）；
     「w=0 却有深点」= 该列根本没参与（覆盖空洞）；
  ③ 侧别：同工况左右两侧分别跑，另一侧只作对照，不当可互换样本。

不判合格，不给阈值。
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

import skirt_follow as F  # noqa: E402

AXES = {"world_y": (0.0, -1.0, 0.0), "lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0)}
THRESH_MM = 10.0


def measure(blend, bone="DEF-thigh.R", axis="world_y", angle=50.0, follow="bone_follow"):
    bpy.ops.wm.open_mainfile(filepath=blend)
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

    # 腿末端位移方向（世界水平）
    pb = arm.pose.bones[bone]
    now = arm.matrix_world @ pb.tail
    rest = arm.matrix_world @ arm.data.bones[bone].tail_local
    travel = Vector((now.x - rest.x, now.y - rest.y, 0.0))
    travel_n = travel.normalized() if travel.length > 1e-5 else None
    travel_deg = round(math.degrees(math.atan2(travel.y, travel.x)) % 360.0, 1) if travel_n else None

    cols, root_head = [], (arm.matrix_world @ arm.data.bones["SKIRT-ROOT"].matrix_local).to_translation()
    for b in arm.data.bones:
        if not b.name.startswith("SKIRT-") or b.name == "SKIRT-ROOT":
            continue
        parts = b.name[len("SKIRT-"):].split("-")
        if len(parts) != 2:
            continue
        i, layer = int(parts[0]), int(parts[1])
        if layer != 2:
            continue
        tip = (arm.matrix_world @ b.matrix_local).to_translation()
        cols.append((i, tip))
    cols.sort()

    applied = []
    if follow == "bone_follow":
        rep = F.apply(arm)
        bpy.context.view_layer.update()
        per_bone = {(r["col"], r["layer"]): r for r in rep}
    else:
        per_bone = {}

    rows = []
    for i, tip in cols:
        if i >= 4:                     # 右侧列只在 4/5 附近，左侧同列表；此处不裁剪，全列都报
            pass
        cd = Vector((tip.x - root_head.x, tip.y - root_head.y, 0.0))
        cd = cd.normalized() if cd.length > 1e-6 else Vector((0.0, 0.0, 0.0))
        dot = round(cd.dot(travel_n), 3) if travel_n else None
        w = round(max(0.0, min(1.0, dot)) ** 2, 3) if dot is not None else None
        az = round(math.degrees(math.atan2(cd.y, cd.x)) % 360.0, 1)
        deg = per_bone.get((i, 2), {}).get("deg")
        rows.append({"col": i, "azimuth_deg": az, "col_dir": [round(cd.x, 3), round(cd.y, 3)],
                     "dot_travel": dot, "w_side": w, "deg_hem": deg})

    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    names = [o.name for o in L.SKIRT_OBJS]
    d = ds[names.index("cloth_long")]
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.objects["cloth_long"].evaluated_get(dg).to_mesh()
    per_col = {}
    deep = []
    for k in range(len(d)):
        if d[k] <= THRESH_MM:
            continue
        p = arm.matrix_world @ me.vertices[k].co
        best, bd = None, None
        for i, tip in cols:
            dd = math.hypot(p.x - tip.x, p.y - tip.y)
            if bd is None or dd < bd:
                best, bd = i, dd
        per_col[best] = per_col.get(best, 0) + 1
        deep.append({"idx": k, "depth_mm": round(float(d[k]), 2), "col": best,
                     "z_below_hip_mm": round((p.z - (arm.matrix_world @ arm.pose.bones[bone].head).z) * 1000, 0)})
    deep.sort(key=lambda r: -r["depth_mm"])
    return {
        "asset": os.path.basename(blend), "bone": bone, "axis": axis, "angle_deg": angle,
        "follow_mode": follow,
        "travel_dir_deg": travel_deg,
        "travel_len_mm": round(travel.length * 1000, 1),
        "columns": rows,
        "points_over_10mm": sum(per_col.values()),
        "points_per_column": {str(k): v for k, v in sorted(per_col.items())},
        "max_mm": round(float(d.max()), 2),
        "top_points": deep[:6],
        "response_flags": {
            "cols_following_with_points": [i for i in per_col
                                           if next((r for r in rows if r["col"] == i), {})
                                           .get("w_side", 0) not in (None, 0)],
            "cols_zero_follow_with_points": [i for i in per_col
                                             if next((r for r in rows if r["col"] == i), {})
                                             .get("w_side", 0) == 0],
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--bone", default="DEF-thigh.R")
    ap.add_argument("--axis", default="world_y", choices=list(AXES))
    ap.add_argument("--angle", type=float, default=50.0)
    ap.add_argument("--follow", default="bone_follow", choices=["static", "bone_follow"])
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = measure(a.blend, a.bone, a.axis, a.angle, a.follow)
    print("ABDIAG " + json.dumps(res, ensure_ascii=False))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None))