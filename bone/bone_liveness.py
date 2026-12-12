# 摘自 rigcheck-binding/千恋万花-鞍马小春/绑定过程石山/koharu_bone_liveness.py（绑定区清空，2026-12-10 抽入工具仓）
"""骨真在肢体里吗：转 DEF 骨，统计被驱动顶点的位置。

这是 AGENTS 里已有的权威判据（「GLB 上转 DEF-thigh 45°，数腿区被驱动顶点占比」）。
本脚本把它做成坐标版：报告「被驱动顶点相对骨头的偏移方向」，
用来回答「骨架是照着哪一版网格摆的」。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, json, os, sys
import numpy as np
from mathutils import Vector

ROOT = sys.argv[sys.argv.index("--") + 1:][0]

CASES = [
    ("sym", "绑定成品/koharu_sym_animated.glb"),
    ("tripo", "绑定成品/koharu_tripo_animated.glb"),
    ("old_vaST", "绑定成品/koharu_animated.glb"),
    ("pbr", "绑定成品/koharu_textured_pbr.glb"),
]

PROBES = [
    ("DEF-upper_arm.L", "XYZ", (0.0, 0.0, 1.0)),   # 绕骨自身轴向拧
    ("DEF-thigh.L", "XYZ", (1.0, 0.0, 0.0)),        # 前后摆
]


def world_verts(mesh, dg):
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    out = co.copy()
    ev.to_mesh_clear()
    return out


def run(tag, rel):
    path = os.path.join(ROOT, rel)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    scene = bpy.context.scene
    arm = next((o for o in scene.objects if o.type == "ARMATURE"), None)
    meshes = [o for o in scene.objects if o.type == "MESH" and len(o.data.vertices) > 100]
    out = {"tag": tag, "file": rel}
    if arm is None or not meshes:
        out["error"] = "no rig or no body mesh"
        return out
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    out["body"] = mesh.name
    out["n_verts"] = len(mesh.data.vertices)

    dg = bpy.context.evaluated_depsgraph_get()
    rest = world_verts(mesh, dg)
    out["rest_bbox_min"] = [round(float(x), 4) for x in rest.min(axis=0)]
    out["rest_bbox_max"] = [round(float(x), 4) for x in rest.max(axis=0)]

    out["probes"] = []
    for bname, mode, axis in PROBES:
        pb = arm.pose.bones.get(bname)
        if pb is None:
            continue
        head = np.array(arm.matrix_world @ pb.head)
        axis_world = np.array(arm.matrix_world.to_3x3() @ Vector(axis))
        axis_world = axis_world / max(float(np.linalg.norm(axis_world)), 1e-9)
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = tuple(np.radians(45.0) * np.array(axis))
        dg.update()
        after = world_verts(mesh, dg)
        d = np.linalg.norm(after - rest, axis=1)
        moved = d > 0.002
        rec = {
            "bone": bname,
            "bone_head": [round(float(x), 4) for x in head],
            "n_moved": int(moved.sum()),
            "moved_frac": round(float(moved.mean()), 4),
            "max_move": round(float(d.max()), 4),
        }
        if moved.sum():
            mv = rest[moved]
            rec["moved_bbox_min"] = [round(float(x), 4) for x in mv.min(axis=0)]
            rec["moved_bbox_max"] = [round(float(x), 4) for x in mv.max(axis=0)]
            rec["moved_centroid"] = [round(float(x), 4) for x in mv.mean(axis=0)]
            rec["centroid_minus_head"] = [round(float(x), 4) for x in (mv.mean(axis=0) - head)]
        out["probes"].append(rec)
        # 复位
        pb.rotation_euler = (0.0, 0.0, 0.0)
        dg.update()
    return out


rep = []
for tag, rel in CASES:
    r = run(tag, rel)
    rep.append(r)
    print(json.dumps(r, ensure_ascii=False, indent=1))

outp = os.path.join(ROOT, ".work", "koharu_bone_liveness.json")
with open(outp, "w", encoding="utf-8") as f:
    json.dump(rep, f, ensure_ascii=False, indent=1)
print("WROTE", outp)
