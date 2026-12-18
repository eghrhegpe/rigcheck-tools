"""skirt_negatives.py — 负样本集合（第十二轮 P1）

为什么要单独一个集合：Precision 需要 FP 的分母，而「真实穿透点」集合里没有非穿透点。
把「代理没覆盖的空间点」全部当负样本会把未知空间、无关空间和该覆盖的空间混在一起。

第一版规则（冻结在输出里，改一处就要改 revision）：
  空间域    裙网格表面顶点（cloth_long / cloth_top），区域限定在 scope 内
  资格      `depth == 0`（不在腿网格体内）
  排除      · 距任一腿网格顶点 < margin_mm（表面容差带）
            · 距任一真值穿透点 < exclusion_mm（穿透邻域）
  采样      全量确定性（不随机、不 seed）；按 sample_id 去重
  身份      mesh|topology|v:顶点号|r:区域，与真值同一套编码
  未知      0 < depth ≤ THRESH 的擦边点单独计数，既不做负样本也不算正样本

    blender -b <blend> --factory-startup -P skirt/skirt_negatives.py -- \
        --truth gt.json --out neg.json --bone DEF-thigh.L --angle 50 --axis lat --frame 30 \
        --topology <geometry_identity>
"""
import json
import sys

import bpy
from mathutils.kdtree import KDTree

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_negative_set/1"
THRESH = 10.0
DEFAULT_MARGIN_MM = 15.0
DEFAULT_EXCLUSION_MM = 20.0


def _build(verts):
    kd = KDTree(len(verts))
    for i, v in enumerate(verts):
        kd.insert(v, i)
    kd.balance()
    return kd


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=0.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--topology", required=True)
    ap.add_argument("--scope", default="thigh,hip,knee,waist")
    ap.add_argument("--margin-mm", type=float, default=DEFAULT_MARGIN_MM)
    ap.add_argument("--exclusion-mm", type=float, default=DEFAULT_EXCLUSION_MM)
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)

    apply_names(L, bpy, a.objs.split(","), a.legs.split(","), a.legbones.split(","))
    truth = read_json(a.truth)
    scope = [s for s in a.scope.split(",") if s]

    # 区域仍按静置姿态判定，与真值共用规则
    from skirt_ground_truth import landmarks, region_of
    l = landmarks()
    rest_reg = {}
    for ob in L.SKIRT_OBJS:
        mw = ob.matrix_world
        rest_reg[ob.name] = [region_of((mw @ v.co).z, l) for v in ob.data.vertices]

    from mathutils import Vector, Quaternion
    pb = L.arm.pose.bones[a.bone]
    pb.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[a.bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0)}[a.axis]
    keys = [(1, 0.0), (12, 0.0), (34, a.angle), (52, a.angle), (60, 0.0)]
    ang = a.angle
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= a.frame <= f1:
            ang = a0 + (a1 - a0) * (a.frame - f0) / float(f1 - f0)
            break
    pb.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(),
                                        ang * 3.141592653589793 / 180.0)
    bpy.context.scene.frame_set(a.frame)
    bpy.context.view_layer.update()

    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    leg_pts = [Vector(p) for V, _F in legs for p in V]
    leg_kd = _build(leg_pts)
    truth_pts = [Vector(p["world_position"]) for p in truth.get("points", [])]
    truth_kd = _build(truth_pts) if truth_pts else None

    margin_m = a.margin_mm / 1000.0
    excl_m = a.exclusion_mm / 1000.0
    out_pts, unknown, excl_surface, excl_near_truth, outside_scope = [], 0, 0, 0, 0
    for k, ob in enumerate(L.SKIRT_OBJS):
        V = skirt[k]
        for i, dmm in enumerate(ds[k]):
            region = rest_reg[ob.name][i]
            if 0.0 < dmm <= THRESH:
                unknown += 1
                continue
            if dmm > THRESH:
                continue                      # 真值点，不属于负样本域
            if region not in scope:
                outside_scope += 1
                continue
            p = Vector(V[i])
            if leg_kd.find(p)[2] < margin_m:
                excl_surface += 1
                continue
            if truth_kd is not None and truth_kd.find(p)[2] < excl_m:
                excl_near_truth += 1
                continue
            out_pts.append({
                "sample_id": "%s|%s|v:%d|r:%s" % (ob.name, a.topology, i, region),
                "mesh": ob.name, "topology": a.topology, "vertex_id": int(i), "region": region,
                "world_position": [round(float(x), 6) for x in p],
                "class": "NEGATIVE", "validity": "VALID",
            })

    doc = {"schema": SCHEMA, "topology": a.topology,
           "pose": {"bone": a.bone, "angle_deg": round(ang, 3), "angle_amplitude_deg": a.angle,
                    "axis": a.axis, "frame": a.frame,
                    "driver_curve": "KEYS=[(1,0),(12,0),(34,A),(52,A),(60,0)]"},
           "rules": {"domain": "cloth_surface_vertices", "meshes": [o.name for o in L.SKIRT_OBJS],
                     "regions_in_scope": scope,
                     "qualify": "depth == 0（不在腿网格体内）",
                     "exclude": ["near_leg_surface<%.1fmm" % a.margin_mm,
                                 "near_truth_point<%.1fmm" % a.exclusion_mm,
                                 "region_not_in_scope"],
                     "sampling": "deterministic_all_qualifying/no_seed",
                     "dedupe": "by_sample_id",
                     "unknown_policy": "0<depth<=%.1fmm 的擦边点单独计数，不进负样本" % THRESH},
           "counts": {"negatives": len(out_pts), "unknown_band": unknown,
                      "excluded_surface_band": excl_surface,
                      "excluded_near_truth": excl_near_truth,
                      "outside_scope": outside_scope},
           "points": out_pts}
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    print("NEGS %s negatives=%d unknown=%d excl_surface=%d excl_truth=%d" % (
        a.out, len(out_pts), unknown, excl_surface, excl_near_truth))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))