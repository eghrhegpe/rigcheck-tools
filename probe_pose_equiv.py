# -*- coding: utf-8 -*-
"""probe_pose_equiv.py — setpose / hinge 收敛的等价性证据（Blender 内跑）

比三样，全部要求**逐位相等**：
  1. 每根 pose bone 的 `matrix_basis`（4×4）
  2. 蒙皮后世界坐标顶点（走 core.eval）
  3. 约束 mute 状态

    blender -b -P _rigcheck/probe_pose_equiv.py -- <rig.glb>
"""
import sys

import bpy
import numpy as np

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, HERE)
from core.eval import vert_array  # noqa: E402
from core.pose import pose_hinge, reset_pose, set_bone_euler  # noqa: E402

_argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv
path = next((a for a in _argv if a.lower().endswith((".glb", ".gltf"))), "")
if not path:
    print("POSE_EQUIV 缺少资产：blender -b -P probe_pose_equiv.py -- <rig.glb>")
    sys.exit(2)

for o in list(bpy.data.objects):
    if o.type in ("MESH", "ARMATURE"):
        bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.import_scene.gltf(filepath=path)
mesh = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]


def state():
    mats = {b.name: np.array(b.matrix_basis, dtype=np.float64) for b in arm.pose.bones}
    mute = {b.name: [c.mute for c in b.constraints] for b in arm.pose.bones}
    return mats, mute, vert_array(mesh)


def old_setpose(deg):
    from mathutils import Matrix
    import math
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        for c in pb.constraints:
            c.mute = True
    t = arm.pose.bones.get("DEF-thigh.L")
    if t:
        t.rotation_mode = "XYZ"
        t.rotation_euler = (math.radians(deg), 0, 0)
    bpy.context.view_layer.update()


def new_setpose(deg):
    reset_pose(arm)
    set_bone_euler(arm, "DEF-thigh.L", deg)


def old_hinge(ao, name, deg, axis):
    from mathutils import Matrix, Vector
    import math
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    mw = ao.matrix_world @ pb.matrix
    hw = mw.to_translation()
    R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ mw)
    bpy.context.view_layer.update()


rows = []


def cmp(tag, m0, m1, mu0, mu1, v0, v1):
    d_mat = max(float(np.max(np.abs(m0[k] - m1[k]))) for k in m0) if m0 else 0.0
    d_v = float(np.max(np.abs(v0 - v1)))
    same_mute = mu0 == mu1
    ok = d_mat == 0.0 and d_v == 0.0 and same_mute
    rows.append((tag, d_mat, d_v, same_mute, "PASS" if ok else "FAIL"))


# A/B：setpose 30°
old_setpose(30.0); s_old = state()
new_setpose(30.0); s_new = state()
cmp("setpose(30°)", s_old[0], s_new[0], s_old[1], s_new[1], s_old[2], s_new[2])

# A/B：hinge chest 25°，绕世界 Z
for name in ("DEF-chest", "DEF-spine"):
    if name not in arm.pose.bones:
        continue
    reset_pose(arm)
    old_hinge(arm, name, 25.0, (0, 0, 1)); h_old = state()
    reset_pose(arm)
    pose_hinge(arm, name, 25.0, (0, 0, 1)); h_new = state()
    cmp("hinge(%s,25°,Z)" % name, h_old[0], h_new[0], h_old[1], h_new[1], h_old[2], h_new[2])

bad = sum(1 for r in rows if r[4] != "PASS")
print("POSE_EQUIV bones=%d" % len(arm.pose.bones))
for tag, dm, dv, sm, v in rows:
    print("  %-22s maxΔmatrix=%.2e maxΔvert=%.2e mute同=%s %s" % (tag, dm, dv, sm, v))
print("VERDICT", "PASS" if bad == 0 else "FAIL")
sys.exit(0 if bad == 0 else 1)
