"""disp_profile：抬脚 40mm 后，沿腿高 z 的中点位移剖面，用来看接缝台阶。

复用口径A步骤：IK_FK 置 0 → 取 DEF-foot 权重顶点最多的网格 → 存 rest，再抬 foot_ik 40mm →
按静止 z（每 5mm 分箱）取该箱内顶点位移中位数。输出 JSON 供画曲线。
用法：blender -b --factory-startup -P disp_profile.py -- <blend> [<out.json>] [--nostretch]
"""
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
OUT = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else None
NOSTRETCH = "--nostretch" in argv
MM = 40.0
BIN = 5.0

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
for n in ("thigh_parent.L", "thigh_parent.R", "thigh_parent", "upper_arm_parent.L"):
    pb = arm.pose.bones.get(n)
    if pb and "IK_FK" in pb.keys():
        pb["IK_FK"] = 0.0
if NOSTRETCH:
    muted = 0
    for pb in arm.pose.bones:
        for c in pb.constraints:
            if c.type == 'STRETCH_TO' and c.enabled:
                c.mute = True
                muted += 1
    print("MUTED", muted)

def snap():
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for m in [o for o in bpy.data.objects if o.type == 'MESH']:
        e = m.evaluated_get(dg)
        me = e.to_mesh()
        out[m.name] = np.array([[(arm.matrix_world.inverted() @ (e.matrix_world @ v.co))[:] for v in me.vertices]])
        e.to_mesh_clear()
    return out, dg

def foot_verts(m):
    gi = [g.index for g in m.vertex_groups if "DEF-foot" in g.name]
    if not gi:
        return None
    gs = set(gi)
    idx = [v.index for v in m.data.vertices if any(g.group in gs and g.weight > 0.5 for g in v.groups)]
    return idx or None

best = None
for m in [o for o in bpy.data.objects if o.type == 'MESH']:
    idx = foot_verts(m)
    if idx and (best is None or len(idx) > best[1]):
        best = (m, len(idx))
if best is None:
    print("DPROF", json.dumps({"file": SRC.split("/")[-1], "error": "NO_FOOT_VERTS"}))
    sys.exit(0)
mesh, nfv = best
rest, _ = snapt = snap()
R0 = rest[mesh.name][0]

rec = {"file": SRC.split("/")[-1], "mesh": mesh.name, "foot_verts": nfv, "nostretch": NOSTRETCH, "sides": {}}
for side in ("L", "R"):
    ik = arm.pose.bones.get(f"foot_ik.{side}")
    if ik is None:
        continue
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
    moved, _ = snap()
    R1 = moved[mesh.name][0]
    d = np.linalg.norm(R1 - R0, axis=1) * 1000.0
    z = R0[:, 2] * 1000.0
    xs = R0[:, 0]
    sel = xs > 0 if side == "L" else xs < 0
    bins = {}
    for i in np.where(sel)[0]:
        b = int(z[i] // BIN)
        bins.setdefault(b, []).append(d[i])
    prof = [[b * BIN, round(float(np.median(v)), 2), len(v)] for b, v in sorted(bins.items()) if len(v) >= 8]
    rec["sides"][side] = {"profile": prof, "move_med": round(float(np.median(d[sel])), 2) if sel.any() else None}
print("DPROF", json.dumps(rec, ensure_ascii=False))
if OUT:
    open(OUT, "w").write(json.dumps(rec, ensure_ascii=False))
