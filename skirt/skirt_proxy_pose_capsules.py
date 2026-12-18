"""skirt_proxy_pose_capsules.py — 代理几何的姿态身份（第十三轮 P0.1，只读 spec）

第十三轮抓住的问题：`skirt_proxy_spec` 里的胶囊端点是**静置姿态世界坐标**，查询时从未随帧重算，
于是 `Recall 0.45 / Precision 2.3%` 是「静置胶囊 vs 弯曲腿」的读数。本脚本把代理几何搬到当前帧：

  · 端点 = 当前帧求值后的 pose_bone.head / tail（armature space）经 matrix_world 变换到世界，
    **不是**旋转静置端点、也不是手工叠父级变换——直接读求值结果，避免重复施加父级；
  · 半径一律沿用 spec 冻结值（本轮只改轴线，不同时改半径/长度）；
  · 每个代理记录 rest_a/rest_b、a/b、端点位移 mm，并产出 pose/geometry 两级 digest。

输出仍是 `skirt_proxy_spec/1`（追加 `pose_binding`），所以下游 `skirt_proxy_coverage` 不用改。

    blender -b <blend> --factory-startup -P skirt/skirt_proxy_pose_capsules.py -- \
        --spec baselines/skirt_proxy_spec_card2_v3.json --out posed_spec.json \
        --bone DEF-thigh.L --angle 50 --axis lat --frame 30
"""
import hashlib
import json
import sys

import bpy

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

A_KEYS = ((1, 0.0), (12, 0.0), (34, 1.0), (52, 1.0), (60, 0.0))  # 幅值位由 --angle 乘上去


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def angle_at(frame, amp):
    keys = [(f, amp * k) for f, k in A_KEYS]
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            return a0 + (a1 - a0) * (frame - f0) / float(f1 - f0)
    return 0.0


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=0.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
    spec = read_json(a.spec)
    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)

    from mathutils import Vector, Quaternion
    sc = bpy.context.scene
    pb = L.arm.pose.bones[a.bone]
    pb.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[a.bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0),
           "abduct": (0.0, 1.0 if a.bone.endswith(".L") else -1.0, 0.0)}[a.axis]
    a_f = angle_at(a.frame, a.angle)
    pb.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(), a_f * 3.141592653589793 / 180.0)
    sc.frame_set(a.frame)
    bpy.context.view_layer.update()

    mw = L.arm.matrix_world
    prox = []
    for c in spec["proxies"]:
        if c["type"] != "capsule":
            prox.append(dict(c))
            continue
        bn = c["proxy_driver_bone"]
        p = L.arm.pose.bones[bn]
        head = mw @ p.head
        tail = mw @ p.tail
        a_new = [round(float(x), 6) for x in head]
        b_new = [round(float(x), 6) for x in tail]
        da = (Vector(a_new) - Vector(c["a"])).length * 1000.0
        db = (Vector(b_new) - Vector(c["b"])).length * 1000.0
        nc = dict(c)
        nc.update({"a": a_new, "b": b_new,
                   "rest_a": list(c["a"]), "rest_b": list(c["b"]),
                   "pose_endpoint_shift_mm": {"a": round(da, 3), "b": round(db, 3)},
                   "radius_m": c["radius_m"],  # 冻结：本轮不改半径
                   "proxy_axis_source": "BONE_HEAD_TAIL/posed_frame",
                   "proxy_pose_identity": {
                       "frame": a.frame, "bone": a.bone, "angle_deg": round(a_f, 3),
                       "axis": a.axis,
                       "pose_frame_id": "%s|f:%d|%s|%.3f|%s" % (spec.get("asset_id", "asset"),
                                                               a.frame, a.bone, a_f, a.axis)}})
        prox.append(nc)

    pose_payload = {c["id"]: {"a": c["a"], "b": c["b"]} for c in prox if c["type"] == "capsule"}
    geom_payload = {c["id"]: {"a": c["a"], "b": c["b"], "radius_m": c["radius_m"]}
                    for c in prox if c["type"] == "capsule"}
    out = dict(spec)
    out["proxies"] = prox
    out["pose_binding"] = {
        "frame": a.frame, "driver_bone": a.bone, "angle_deg": round(a_f, 3),
        "angle_amplitude_deg": a.angle, "axis": a.axis,
        "driver_curve": "KEYS=[(1,0),(12,0),(34,A),(52,A),(60,0)]",
        "pose_frame_id": "%s|f:%d|%s|%.3f|%s" % (spec.get("asset_id", "asset"), a.frame, a.bone, a_f, a.axis),
        "endpoint_source": "EVALUATED_POSE_BONE_HEAD_TAIL_IN_WORLD",
        "coordinate_frame": "blender-scene-world/+Z-up/meters",
        "radius_policy": "FROZEN_FROM_REST_SPEC（本轮只更新轴线端点）",
        "pose_transform_digest": digest(pose_payload),
        "proxy_geometry_digest": digest(geom_payload),
        "proxy_radius_revision": digest({c["id"]: c["radius_m"] for c in prox if c["type"] == "capsule"}),
    }
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print("POSED_SPEC %s frame=%d angle=%.3f pose=%s geom=%s" % (
        a.out, a.frame, a_f, out["pose_binding"]["pose_transform_digest"],
        out["pose_binding"]["proxy_geometry_digest"]))
    for c in prox:
        if c["type"] == "capsule":
            print("  %-12s shift a=%.1fmm b=%.1fmm r=%.1fmm" % (
                c["id"], c["pose_endpoint_shift_mm"]["a"], c["pose_endpoint_shift_mm"]["b"],
                c["radius_m"] * 1000))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
