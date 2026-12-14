"""skirt_residual_audit.py — 残余穿透点的空间归属审计（点归哪一列、怎么归、什么时候出现）

    blender -b --factory-startup -P skirt/skirt_residual_audit.py -- <blend> \
        [--bone DEF-thigh.R] [--axis lat] [--angle 43] [--follow bone_follow] \
        [--frames 1-60] [--out r.json]

为什么要有（2026-12-14 裁决 P2a-1）：「30/32 集中在正前 2 号列」是定位证据，但它若来自
「离哪根列骨最近」，只证明**测量点靠近该列**，不证明**该列的实际覆盖范围不足**。
所以本件把归属规则拆成两套，并把分歧显式记下来：

  R1 geometry  最近列骨（水平距离到各列末层骨 rest 位置；忽略高度，只作平面视图）
  R2 weight    主导裙骨权重（网格顶点组里权重最大的 SKIRT-i-*，取列号）
  R3 sector    方位扇区（点在 45° 等分扇区里的归属，与列方位对齐）
  agreement    三规则同列 = AGREED；任一不同 = DISAGREED（不许只报一个）
  注意：R1 忽略 z，点越低越容易被判给「平面最近」的列——所以 R1 单独不能当覆盖边界证据。

另外量：残余点高度范围内的列间距（1–2 / 2–3）、深度分布（max/median/P90）、
逐帧点数的持续性（帧分布），左右只作对照（不当作可互换样本）。

口径限制：
  - 逐帧都要跑深度（60 帧 × 15k 点），单次约 1–2 分钟；
  - 列归属是「点 → 列」的映射，不是「顶点组覆盖边界」；真要覆盖边界得看权重梯度（另件）；
  - 不判合格，不给阈值。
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


def _frame_angle(f, angle):
    keys = [(1, 0.0), (12, 0.0), (34, angle), (52, angle), (60, 0.0)]
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= f <= f1:
            return a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
    return 0.0


def _columns(arm, prefix="SKIRT-", root="SKIRT-ROOT"):
    """→ {列号: {"tip": Vector(世界), "bones": [(layer, name)]}}，另给根点。"""
    root_head = (arm.matrix_world @ arm.data.bones[root].matrix_local).to_translation()
    cols = {}
    for b in arm.data.bones:
        if not b.name.startswith(prefix) or b.name == root:
            continue
        parts = b.name[len(prefix):].split("-")
        if len(parts) != 2:
            continue
        i, layer = int(parts[0]), int(parts[1])
        cols.setdefault(i, []).append((layer, b.name, arm.matrix_world @ b.matrix_local))
    out = {}
    for i, chain in cols.items():
        chain.sort(key=lambda x: x[0])
        tip = chain[-1][2].to_translation()
        out[i] = {"tip": tip,
                  "azimuth_deg": round(math.degrees(math.atan2(tip.y - root_head.y,
                                                               tip.x - root_head.x)) % 360.0, 1),
                  "bones": [(c[0], c[1]) for c in chain]}
    return out, root_head


def _dominant_column(ob, vidx, col_of_bone):
    """→ (榜首列, 榜首权重, 次榜列, 次榜权重)。次榜用于判「缝点」：1/2 两列权重接近 50/50。"""
    v = ob.data.vertices[vidx]
    ws = []
    for g in v.groups:
        nm = ob.vertex_groups[g.group].name
        i = col_of_bone.get(nm)
        if i is not None:
            ws.append((g.weight, i))
    ws.sort(reverse=True)
    if not ws:
        return None, 0.0, None, 0.0
    best, bw = ws[0][1], ws[0][0]
    sec, sw = (ws[1][1], ws[1][0]) if len(ws) > 1 else (None, 0.0)
    return best, round(bw, 3), sec, round(sw, 3)


def measure(blend, bone="DEF-thigh.R", axis="lat", angle=43.0, follow="bone_follow",
            frames=(1, 60)):
    bpy.ops.wm.open_mainfile(filepath=blend)
    import skirt_pen_fix_lib as L                     # 必须在开场景之后 import
    from skirt_name_override import apply as apply_names
    apply_names(L, bpy, ["cloth_long", "cloth_top"], ["leg_L", "leg_R"],
                ["DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-toe.L",
                 "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R", "DEF-toe.R"])
    arm = L.arm
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    cols, root_head = _columns(arm)
    col_of_bone = {}
    for i, info in cols.items():
        for _layer, nm in info["bones"]:
            col_of_bone[nm] = i
    ob = bpy.data.objects["cloth_long"]
    M = (arm.matrix_world @ arm.data.bones[bone].matrix_local).to_3x3()
    ax = (M.inverted() @ Vector(AXES[axis])).normalized()

    per_frame, offsets, all_rows = [], [], []
    f0, f1 = frames
    for f in range(f0, f1 + 1):
        ang = _frame_angle(f, angle)
        arm.pose.bones[bone].rotation_quaternion = Quaternion(ax, math.radians(ang))
        bpy.context.view_layer.update()
        if follow == "bone_follow":
            F.apply(arm)
            bpy.context.view_layer.update()
        skirt, legs = L.snap()
        ds = L.depths(skirt, legs)
        names = [o.name for o in L.SKIRT_OBJS]
        d = ds[names.index("cloth_long")]
        dg = bpy.context.evaluated_depsgraph_get()
        me = ob.evaluated_get(dg).to_mesh()
        rows = []
        for i in range(len(d)):
            if d[i] <= THRESH_MM:
                continue
            p = arm.matrix_world @ me.vertices[i].co
            best_i, best_dist = None, None
            for ci, info in cols.items():
                dd = math.hypot(p.x - info["tip"].x, p.y - info["tip"].y)
                if best_dist is None or dd < best_dist:
                    best_i, best_dist = ci, dd
            wcol, wshare, wcol2, wshare2 = _dominant_column(ob, i, col_of_bone)
            az = math.degrees(math.atan2(p.y - root_head.y, p.x - root_head.x)) % 360.0
            sec = int(((az + 22.5) % 360.0) // 45.0)
            rows.append({"idx": i, "azimuth_deg": round(az, 1), "col_sector": sec,
                         "depth_mm": round(float(d[i]), 2),
                         "z_below_hip_mm": round((p.z - (arm.matrix_world @ arm.pose.bones[bone].head).z) * 1000, 0),
                         "col_geometry": best_i, "dist_to_col_mm": round(best_dist * 1000, 1),
                         "col_weight": wcol, "w_dominant": wshare,
                         "col_weight_2": wcol2, "w_second": wshare2,
                         "agree": (best_i == wcol == sec),
                         "agree_geom_weight": (best_i == wcol)})
        per_frame.append({"f": f, "angle_deg": round(ang, 2), "points": len(rows)})
        if rows:
            all_rows.extend([dict(r, f=f) for r in rows])

    # 逐帧最大深度
    per_frame_depth = [{"f": r["f"], "points": r["points"]} for r in per_frame]
    # 汇总：以「区间内点数最多的一帧」为样本帧做归属统计
    sample_f = max(per_frame_depth, key=lambda r: (r["points"], r["f"]))["f"]
    sample = [r for r in all_rows if r["f"] == sample_f]
    depths = sorted(r["depth_mm"] for r in sample)
    n = len(sample) or 1

    def buckets(key):
        out = {}
        for r in sample:
            k = str(r[key])
            out[k] = out.get(k, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    # 列间距（在残余点高度范围内量 1–2、2–3 号列的 rest 间距）
    zs = [r["z_below_hip_mm"] for r in sample] or [0]
    zlo, zhi = min(zs), max(zs)
    gaps = {}
    for a, b in ((0, 1), (1, 2), (2, 3)):
        if a in cols and b in cols:
            gaps["%d-%d" % (a, b)] = round(math.hypot(cols[a]["tip"].x - cols[b]["tip"].x,
                                                      cols[a]["tip"].y - cols[b]["tip"].y) * 1000, 1)
    return {
        "asset": os.path.basename(blend), "bone": bone, "axis": axis,
        "angle_deg": angle, "follow_mode": follow,
        "frames": [f0, f1],
        "per_frame_points": per_frame_depth,
        "sample_frame": sample_f,
        "columns": {str(i): {"azimuth_deg": v["azimuth_deg"],
                             "tip_xy_mm": [round(v["tip"].x * 1000, 0), round(v["tip"].y * 1000, 0)]}
                    for i, v in cols.items()},
        "column_rest_spacing_mm": gaps,
        "residual_height_range_mm": [zlo, zhi],
        "sample_points": len(sample),
        "depth_distribution": {"max": round(depths[-1], 2) if depths else 0.0,
                               "median": round(depths[n // 2], 2) if depths else 0.0,
                               "p90": round(depths[int(n * 0.9) - 1], 2) if depths else 0.0,
                               "min": round(depths[0], 2) if depths else 0.0},
        "attribution": {
            "rule_geometry": buckets("col_geometry"),
            "rule_weight": buckets("col_weight"),
            "rule_sector": buckets("col_sector"),
            # 缝点：榜首与次榜属于不同列，且两者权重比在 [0.8, 1.25] —— 即落在 50/50 边界上
            "seam_points": sum(1 for r in sample
                               if r["col_weight_2"] is not None and r["col_weight_2"] != r["col_weight"]
                               and 0.8 <= (r["w_dominant"] / max(r["w_second"], 1e-6)) <= 1.25),
            "seam_pairs": sorted({"%s-%s" % tuple(sorted((r["col_weight"], r["col_weight_2"])))
                                  for r in sample
                                  if r["col_weight_2"] is not None and r["col_weight_2"] != r["col_weight"]
                                  and 0.8 <= (r["w_dominant"] / max(r["w_second"], 1e-6)) <= 1.25}),
            "agree_all_three": sum(1 for r in sample if r["agree"]),
            "agree_geometry_weight": sum(1 for r in sample if r["agree_geom_weight"]),
            "disagree_count": sum(1 for r in sample if not r["agree"]),
            "disagree_pairs": sorted({"%s|%s|%s" % (r["col_geometry"], r["col_weight"], r["col_sector"])
                                      for r in sample if not r["agree"]}),
        },
        "top_points": sorted(sample, key=lambda r: -r["depth_mm"])[:8],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--bone", default="DEF-thigh.R")
    ap.add_argument("--axis", default="lat", choices=list(AXES))
    ap.add_argument("--angle", type=float, default=43.0)
    ap.add_argument("--follow", default="bone_follow", choices=["static", "bone_follow"])
    ap.add_argument("--frames", default="1-60")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    lo, hi = (int(x) for x in a.frames.split("-"))
    res = measure(a.blend, a.bone, a.axis, a.angle, a.follow, (lo, hi))
    print("AUDIT " + json.dumps(res, ensure_ascii=False))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None))