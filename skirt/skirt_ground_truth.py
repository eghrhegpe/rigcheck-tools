"""skirt_ground_truth.py — GroundTruthSet（第十一轮 P0）

真值定义（裁决原文）：裙片真实网格与碰撞对象之间的**实际穿透测量**。
这里不是再抽样一遍顶点，而是把现有的逐顶点精确穿深（`skirt_pen_core.depths`，对腿网格做封闭体内判定）
导出成带稳定身份的集合：

    sample_id = mesh|topology|v:顶点号|r:区域

region 用**静置姿态**的解剖带判定（waist / hip / thigh / knee），所以换姿势不会让同一个点改区域——
区域一旦随姿势漂移，跨工况的区域统计就没法比。

    blender -b <blend> --factory-startup -P skirt/skirt_ground_truth.py -- \
        --out gt.json --bone DEF-thigh.L --angle 50 --axis lat --frame 40 [--follow static]

输出 schema `skirt_ground_truth/1`。只导出 depth > THRESH 的点（真值是「真实穿透点集合」，
不是所有顶点）。
"""
import json
import sys

import bpy

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_ground_truth/1"
REGION_RULE = "rest_pose_anatomical_band/thigh_head=hip,thigh_tail=knee,shin_tail=ankle"
THRESH = 10.0


def _w(pb, attr):
    return (L.arm.matrix_world @ getattr(pb, attr)).copy()


def landmarks():
    """髋/膝/踝的世界 z（左右取均值）。缺骨即报错，不猜。"""
    need = ("DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R")
    miss = [n for n in need if n not in L.arm.pose.bones]
    if miss:
        raise RuntimeError("缺骨：%s" % miss)
    hip = (_w(L.arm.pose.bones["DEF-thigh.L"], "head").z + _w(L.arm.pose.bones["DEF-thigh.R"], "head").z) / 2
    knee = (_w(L.arm.pose.bones["DEF-thigh.L"], "tail").z + _w(L.arm.pose.bones["DEF-thigh.R"], "tail").z) / 2
    ankle = (_w(L.arm.pose.bones["DEF-shin.L"], "tail").z + _w(L.arm.pose.bones["DEF-shin.R"], "tail").z) / 2
    return {"hip_z": hip, "knee_z": knee, "ankle_z": ankle}


def region_of(z, l):
    if z >= l["hip_z"]:
        return "waist"
    if z >= l["hip_z"] - 0.06:
        return "hip"
    if z >= l["knee_z"]:
        return "thigh"
    return "knee"


def rest_regions():
    """静置姿态下每个 (网格, 顶点号) 的区域，之后不再随姿势改变。"""
    l = landmarks()
    out = {}
    for ob in L.SKIRT_OBJS:
        mw = ob.matrix_world
        out[ob.name] = [region_of((mw @ v.co).z, l) for v in ob.data.vertices]
    return out


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=0.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=40)
    ap.add_argument("--follow", default="static")
    ap.add_argument("--topology", default="")
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
    out_path, bone, angle, frame = a.out, a.bone, a.angle, a.frame
    kv = {"--axis": a.axis, "--follow": a.follow}
    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)

    reg = rest_regions()
    sc = bpy.context.scene
    pb = L.arm.pose.bones[bone]
    pb.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[bone].matrix_local).to_3x3()
    from mathutils import Vector, Quaternion  # noqa: E402  (Blender 内才有)
    axis = kv.get("--axis", "lat")
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0)}[axis]
    # 角度必须与驱动曲线一致，否则「同一姿态」只是名字相同：
    # KEYS = [(1,0),(12,0),(34,A),(52,A),(60,0)]，frame 30 时还在爬坡（约 0.82A）
    keys = [(1, 0.0), (12, 0.0), (34, angle), (52, angle), (60, 0.0)]
    a_f = angle
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= frame <= f1:
            a_f = a0 + (a1 - a0) * (frame - f0) / float(f1 - f0)
            break
    pb.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(),
                                        a_f * 3.141592653589793 / 180.0)
    sc.frame_set(frame)
    bpy.context.view_layer.update()

    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    topo = a.topology
    points, below = [], 0
    for k, ob in enumerate(L.SKIRT_OBJS):
        V = skirt[k]
        for i, dmm in enumerate(ds[k]):
            if dmm <= THRESH:
                below += 1
                continue
            p = V[i]
            points.append({
                "sample_id": "%s|%s|v:%d|r:%s" % (ob.name, topo, i, reg[ob.name][i]),
                "mesh": ob.name, "topology": topo, "vertex_id": int(i),
                "region": reg[ob.name][i],
                "world_position": [round(float(x), 6) for x in p],
                "depth_mm": round(float(dmm), 3),
                "validity": "VALID",
            })
    doc = {"schema": SCHEMA, "frame": frame,
           "pose": {"bone": bone, "angle_deg": round(a_f, 3), "angle_amplitude_deg": angle,
                    "axis": axis, "follow_mode": kv.get("--follow", "static"),
                    "driver_curve": "KEYS=[(1,0),(12,0),(34,A),(52,A),(60,0)]"},
           "threshold_mm": THRESH,
           "sampling": {"rule": "all_candidate_vertices/exact_depth_vs_leg_mesh", "topology": topo,
                        "region_rule": REGION_RULE, "below_threshold": below},
           "landmarks_z": {k: round(v, 4) for k, v in landmarks().items()},
           "counts": {"points": len(points)},
           "points": points}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("GT %s points=%d frame=%d bone=%s angle=%.1f" % (out_path, len(points), frame, bone, angle))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))