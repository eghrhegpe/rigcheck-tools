"""skirt_mesh_proxy_research.py — 局部网格代理候选（ProxyCapabilityStudy P0，RESEARCH ONLY）

两个候选，都从**当前帧实际人体网格**膝带裁出来，只写 `--out`，不接求解器、不进 baselines 生产段：

  A  knee_band_patch      ：膝带原始三角面（保留真实形状，开放补片）
  B  knee_band_simplified ：同一批面按固定 8mm 栅格量化顶点（固定算法/参数），去掉退化面

两者都带独立几何身份：`geometry_digest`（顶点+面）、`topology_digest`（连通/边表）、
`generator_revision`（算法名+参数），以及 pose 身份。开放补片**没有**闭合体语义，
所以只能做表面邻近查询——这一点写进 `declared_capability`，不许事后补。

    blender -b <blend> --factory-startup -P skirt/skirt_mesh_proxy_research.py -- \
        --out mesh_candidates.json --pose-spec posed_spec.json --mesh leg_R --frame 30 --angle 50 --axis lat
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

SCHEMA = "skirt_mesh_proxy_candidates/1"
BAND_MM = 60.0
GRID_MM = 8.0


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pose-spec", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=50.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--mesh", default="leg_R")
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)
    posed = read_json(a.pose_spec)
    pb = posed["pose_binding"]

    from mathutils import Vector, Quaternion
    sc = bpy.context.scene
    pbone = L.arm.pose.bones[a.bone]
    pbone.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[a.bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0),
           "abduct": (0.0, 1.0 if a.bone.endswith(".L") else -1.0, 0.0)}[a.axis]
    amp = a.angle
    a_f = amp
    for (f0, a0), (f1, a1) in zip([(1, 0.0), (12, 0.0), (34, amp), (52, amp), (60, 0.0)],
                                  [(12, 0.0), (34, amp), (52, amp), (60, 0.0)]):
        if f0 <= a.frame <= f1:
            a_f = a0 + (a1 - a0) * (a.frame - f0) / float(f1 - f0)
            break
    pbone.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(), a_f * 3.141592653589793 / 180.0)
    sc.frame_set(a.frame)
    bpy.context.view_layer.update()

    mw = L.arm.matrix_world
    hip = mw @ L.arm.pose.bones[a.mesh.replace("leg_", "DEF-thigh.").replace("leg_R", "DEF-thigh.L")
                                if False else ("DEF-thigh.L" if a.mesh == "leg_R" else "DEF-thigh.R")].head
    knee = mw @ L.arm.pose.bones[("DEF-thigh.L" if a.mesh == "leg_R" else "DEF-thigh.R")].tail
    ankle = mw @ L.arm.pose.bones[("DEF-shin.L" if a.mesh == "leg_R" else "DEF-shin.R")].tail
    u = ((knee - hip).normalized() + (ankle - knee).normalized()).normalized()

    dg = bpy.context.evaluated_depsgraph_get()
    ob = bpy.data.objects[a.mesh]
    oe = ob.evaluated_get(dg)
    me = oe.to_mesh()
    ob_mw = oe.matrix_world
    verts = [ob_mw @ v.co for v in me.vertices]
    faces = [tuple(p.vertices) for p in me.polygons]
    oe.to_mesh_clear()

    keep_v = {i for i, v in enumerate(verts) if abs((v - knee).dot(u)) <= BAND_MM / 1000.0}
    patch_faces = [f for f in faces if all(i in keep_v for i in f)]
    used = sorted({i for f in patch_faces for i in f})
    remap = {old: new for new, old in enumerate(used)}
    A_verts = [verts[i] for i in used]
    A_faces = [tuple(remap[i] for i in f) for f in patch_faces]

    # 确定性简化：固定 8mm 栅格量化 + 去重（无随机、无参数搜索）
    cell = {}
    B_verts, vmap = [], {}
    for i, v in enumerate(A_verts):
        key = tuple(round(float(c) / (GRID_MM / 1000.0)) for c in v)
        if key not in cell:
            cell[key] = len(B_verts)
            B_verts.append([round(float(x), 5) for x in (Vector(key) * (GRID_MM / 1000.0))])
        vmap[i] = cell[key]
    B_faces, seen = [], set()
    for f in A_faces:
        nf = []
        for i in f:
            j = vmap[i]
            if not nf or nf[-1] != j:
                nf.append(j)
        if len(nf) >= 3 and nf[0] != nf[-1]:
            nf = nf[:-1] if nf[-1] == nf[0] else nf
        if len(nf) < 3:
            continue
        key = tuple(sorted(nf))
        if key in seen:
            continue
        seen.add(key)
        B_faces.append(tuple(nf))

    def geom(verts_, faces_):
        g = digest({"v": [[round(float(x), 6) for x in v] for v in verts_],
                    "f": [list(f) for f in faces_]})
        edges = sorted({tuple(sorted((f[i], f[(i + 1) % len(f)]))) for f in faces_ for i in range(len(f))})
        topo = digest({"v": len(verts_), "f": len(faces_), "e": edges})
        return g, topo

    ga, ta = geom(A_verts, A_faces)
    gb, tb = geom(B_verts, B_faces)
    doc = {"schema": SCHEMA, "readonly": True, "decision": "RESEARCH_ONLY",
           "pose_binding": pb, "source_mesh": a.mesh, "band_mm": BAND_MM,
           "generator": {"raw": "KNEE_BAND_FACE_SUBSET(no_modification)",
                         "simplified": "GRID_QUANTIZE_DEDUP(grid_mm=%g,no_random)" % GRID_MM},
           "candidates": {
               "knee_band_patch": {"verts": [[round(float(x), 6) for x in v] for v in A_verts],
                                   "faces": [list(f) for f in A_faces],
                                   "geometry_digest": ga, "topology_digest": ta,
                                   "closed": False,
                                   "declared_capability": "MESH_SURFACE_PROXIMITY",
                                   "uv_face_count": len(A_faces), "vertex_count": len(A_verts)},
               "knee_band_simplified": {"verts": B_verts, "faces": [list(f) for f in B_faces],
                                        "geometry_digest": gb, "topology_digest": tb,
                                        "closed": False,
                                        "declared_capability": "MESH_SURFACE_PROXIMITY",
                                        "uv_face_count": len(B_faces), "vertex_count": len(B_verts)}},
           "note": ("开放补片没有闭合体语义：只声明表面邻近查询，不许事后加体积判定；"
                    "deep_interior 能力一律 UNSUPPORTED_CAPABILITY")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("MESH_CANDIDATES %s A=%dv/%df B=%dv/%df" % (
        a.out, len(A_verts), len(A_faces), len(B_verts), len(B_faces)))
    for k, c in doc["candidates"].items():
        print("  %-22s geom=%s topo=%s" % (k, c["geometry_digest"], c["topology_digest"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
