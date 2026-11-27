"""pose_edge_by_obj.py — 摆一根骨，按物体报“边长绝对增量”最坏值

    blender -b x.blend -P pose_edge_by_obj.py -- --bone mixamorig:Head --axis X --deg 45 [--glb x.glb]

用途：整体最坏值只有一根骨的 92mm 时，需要知道是哪块网格在撕。
按物体拆开看，通常一眼就能指到头发/衣摆/描边壳。
--glb 时先在一个空场景里导入 GLB，量的是交付物而不是工程文件。
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Euler, Matrix


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            if i + 1 < len(a) and not a[i + 1].startswith("--"):
                kv[a[i].lstrip("-")] = a[i + 1]
                i += 2
            else:
                kv[a[i].lstrip("-")] = "1"
                i += 1
        else:
            i += 1
    return kv


def eval_edges(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for ob in objs:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        n = len(me.vertices)
        if n and len(me.edges):
            co = np.empty(n * 3)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            ed = np.empty(len(me.edges) * 2, dtype=np.int32)
            me.edges.foreach_get("vertices", ed)
            ed = ed.reshape(-1, 2)
            out[ob.name] = (co, ed)
        oe.to_mesh_clear()
    return out


def main():
    o = opts()
    if o.get("glb"):
        bpy.ops.import_scene.gltf(filepath=os.path.abspath(o["glb"]))
    bone = o.get("bone")
    axis = o.get("axis", "X").upper()
    deg = float(o.get("deg", 45))
    gate = float(o.get("gate", 8.91))

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE"]
    arms.sort(key=lambda a: len(a.data.bones), reverse=True)
    arm = arms[0]
    ms = [ob for ob in bpy.data.objects if ob.type == "MESH" and ob.vertex_groups]

    base = eval_edges(ms)
    pb = arm.pose.bones.get(bone)
    if pb is None:
        print(f"NO_BONE {bone}")
        return 2
    idx = "XYZ".index(axis)
    for q in arm.pose.bones:
        q.matrix_basis = Matrix.Identity(4)
        q.rotation_mode = "XYZ"
    e = [0.0, 0.0, 0.0]
    e[idx] = math.radians(deg)
    # 必须整体赋一个新 Euler：只改 rotation_euler[i] 有时不触发重算（实测）
    pb.rotation_euler = Euler(e, "XYZ")
    bpy.context.view_layer.update()

    cur = eval_edges(ms)
    rows = []
    for name, (co, ed) in cur.items():
        if name not in base:
            continue
        c0, ed0 = base[name]
        if len(ed) != len(ed0):
            continue
        l0 = np.linalg.norm(c0[ed0[:, 0]] - c0[ed0[:, 1]], axis=1)
        l1 = np.linalg.norm(co[ed[:, 0]] - co[ed[:, 1]], axis=1)
        d = np.abs(l1 - l0)
        # 同步量“接缝错位”：相邻两顶点位移向量之差。
        # 硬分段（每块 100% 一根骨）边长完全不变，但整块会滑开，边长判据看不见。
        da = co[ed[:, 0]] - c0[ed0[:, 0]]
        db = co[ed[:, 1]] - c0[ed0[:, 1]]
        jump = np.linalg.norm(da - db, axis=1)
        rows.append((float(d.max()), float(np.percentile(d, 99)), int((d > gate).sum()),
                     float(jump.max()), name))
    rows.sort(reverse=True)
    print(f"OBJ {'name':42s} {'maxL':>8s} {'p99L':>7s} {'gt':>5s} {'maxJump':>8s}")
    for mx, p99, gt, jump, name in rows[:8]:
        print(f"OBJ {name:42s} max={mx:8.2f}mm p99={p99:6.2f} gt={gt:5d} jump={jump:8.2f}mm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
