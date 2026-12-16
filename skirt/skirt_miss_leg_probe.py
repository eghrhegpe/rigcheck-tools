"""skirt_miss_leg_probe.py — 未覆盖真值点的「到底在哪条腿里」诊断（第十三轮，只读）

背景：膝部真值点被量出 79–89mm 穿深，却离 shin 胶囊表面 79–93mm。这两个数不可能同时成立于「同一条腿的实体」，
所以先分清：点在哪条腿体内、到每条腿网格表面的距离、按单腿重算的穿深是多少。

    blender -b <blend> --factory-startup -P skirt/skirt_miss_leg_probe.py -- \
        --truth gt.json --audit shape_audit.json --out miss_leg_probe.json \
        --bone DEF-thigh.L --angle 50 --axis lat --frame 30
"""
import json
import sys

import bpy
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")

import skirt_pen_core as core  # noqa: E402
import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_miss_leg_probe/1"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--audit", required=True, help="skirt_proxy_audit 输出（取未覆盖名单）")
    ap.add_argument("--spec", default=None, help="给了就把『胶囊端点按当前姿态驱动骨重算』的对照也打出来")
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

    apply_names(L, bpy, a.objs.split(","), a.legs.split(","), a.legbones.split(","))
    truth = json.loads(open(a.truth, encoding="utf-8").read())
    audit = json.loads(open(a.audit, encoding="utf-8").read())
    uncovered = {r["sample_id"] for r in audit["miss_audit"] if not r["covered_by_any"]}
    pos = {p["sample_id"]: p["world_position"] for p in truth["points"]}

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

    legs = core.legs_snapshot(L.LEG_OBJS)
    segs = core.leg_segments(L.arm, L.LEGNAMES)
    hp = core.hip_plane(segs)
    per_leg = []
    for V, F in legs:
        tree = core.closed_tree(V, F, hp[0], hp[1], L.WELD)
        bvh = BVHTree.FromPolygons([tuple(v) for v in V], [list(map(int, f)) for f in F],
                                   all_triangles=False, epsilon=0.0)
        per_leg.append((tree, bvh))

    posed = {}
    if a.spec:
        spec = json.loads(open(a.spec, encoding="utf-8").read())
        for c in spec.get("proxies", []):
            bone = c.get("proxy_driver_bone") or c.get("bone")
            pbb = L.arm.pose.bones.get(bone)
            if pbb is None:
                continue
            ha = (L.arm.matrix_world @ pbb.head)
            tb = (L.arm.matrix_world @ pbb.tail)
            posed[c["id"]] = {"a": ha, "b": tb, "radius_mm": float(c["radius_m"]) * 1000.0,
                              "bone": bone}

    rows = []
    for sid in sorted(uncovered):
        pv = Vector(tuple(pos[sid]))
        row = {"sample_id": sid, "by_leg": {}}
        for ob, (tree, bvh) in zip(L.LEG_OBJS, per_leg):
            d_single = core.depth([tree], pv) * 1000.0
            near = bvh.find_nearest(pv)
            surf = None if (near is None or near[0] is None) else near[3] * 1000.0
            row["by_leg"][ob.name] = {"inside_depth_mm": round(d_single, 2),
                                      "surface_dist_mm": None if surf is None else round(surf, 2)}
        if posed:
            row["posed_capsule_compare"] = {}
            for pid, pc in posed.items():
                dist = _seg_dist_mm(pv, pc["a"], pc["b"])
                row["posed_capsule_compare"][pid] = {
                    "axis_mm": round(dist, 2),
                    "signed_mm": round(dist - pc["radius_mm"], 2),
                    "would_hit": (dist - pc["radius_mm"]) <= 0.0,
                    "bone": pc["bone"]}
        rows.append(row)

    doc = {"schema": SCHEMA, "frame": a.frame, "angle_deg": round(ang, 3),
           "note": ("逐腿重算：inside_depth>0 = 该点在这条腿体内；surface_dist = 到该腿网格表面距离。"
                    "两者同时很大说明『体内判定』与『最近表面』不是同一条腿。"),
           "counts": {"uncovered": len(rows)}, "points": rows}
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    for row in rows:
        extra = ""
        if row.get("posed_capsule_compare"):
            extra = " posed=" + str({k: (v["signed_mm"], v["would_hit"])
                                     for k, v in row["posed_capsule_compare"].items()})
        print("MISSLEG %-44s %s%s" % (row["sample_id"], row["by_leg"], extra))
    return 0


def _seg_dist_mm(p, a, b):
    u = b - a
    L2 = float(u.length_squared)
    if L2 < 1e-18:
        return (p - a).length * 1000.0
    t = max(0.0, min(1.0, float((p - a).dot(u)) / L2))
    return (p - (a + t * u)).length * 1000.0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))