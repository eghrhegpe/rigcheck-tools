"""skirt_anatomical_side_probe.py — 静置姿态解剖侧审计（第十二轮 P0 证据）

只做一件事：在静置姿态（frame 1、无驱动）量骨 head 的 x 与腿网格质心 x，连同配置里的方向标签，
交给 `skirt_anatomical_side.build()` 生成侧别表。**不改场景、不驱动、不判定穿透。**

    blender -b <blend> --factory-startup -P skirt/skirt_anatomical_side_probe.py -- \
        --plan configs/skirt_follow_36_card2_v3.json --out side_audit.json
"""
import json
import sys

import bpy

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

BONES = ("DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R",
         "DEF-foot.L", "DEF-foot.R")
MESHES = ("leg_L", "leg_R", "cloth_long", "cloth_top")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=None, help="取 directions 的配置；不给则只审计骨与网格")
    ap.add_argument("--bones", default=",".join(BONES))
    ap.add_argument("--meshes", default=",".join(MESHES))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        print("NO_ARMATURE")
        return 2
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()

    bones = {}
    for nm in [b for b in a.bones.split(",") if b]:
        pb = arm.data.bones.get(nm)
        if pb is None:
            continue
        hx = float((arm.matrix_world @ pb.head_local).x)
        bones[nm] = {"head_x": round(hx, 6)}

    meshes = {}
    for nm in [m for m in a.meshes.split(",") if m]:
        ob = bpy.data.objects.get(nm)
        if ob is None or ob.type != "MESH" or not len(ob.data.vertices):
            continue
        mw = ob.matrix_world
        cx = sum((mw @ v.co).x for v in ob.data.vertices) / len(ob.data.vertices)
        meshes[nm] = {"centroid_x": round(float(cx), 6),
                      "verts": len(ob.data.vertices)}

    directions = []
    if a.plan:
        plan = read_json(a.plan)
        directions = [{"direction_id": d["id"], "driver_bone": d["bone"]} for d in plan["directions"]]

    doc = {"schema": "skirt_anatomical_side_audit/1",
           "armature": arm.name, "rest_pose": {"frame": 1},
           "bones": bones, "meshes": meshes, "directions": directions}
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    print("SIDEAUDIT %s bones=%d meshes=%d directions=%d" % (a.out, len(bones), len(meshes), len(directions)))
    for nm, b in bones.items():
        print("  bone %-14s head_x=%+.4f" % (nm, b["head_x"]))
    for nm, m in meshes.items():
        print("  mesh %-14s centroid_x=%+.4f" % (nm, m["centroid_x"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))