# -*- coding: utf-8 -*-
"""tpose_shot.py — 把骨架真的摆成 T 姿再出图（不是只转一根 upper_arm）

    blender -b x.blend -P papers/tpose_shot.py -- [--out dir] [--res 720x900] [--views front,side]

为什么单独写：之前给用户看的"T 姿"图只把 `upper_arm` 绕世界 Y 转到水平，
**只转了一侧、前后臂/手还沿用 A 姿角度**，肘是折的、另一条胳膊还垂着——那不是 T。

这里按解剖链把 `shoulder→upper_arm→forearm→hand` 依次用 `pose_bone.matrix`
直接指定世界朝向（Y 轴指向 ±X 水平），每根骨落到目标再算下一根，避免父子链互相覆盖；
摆姿前静音全部约束（`COPY_TRANSFORMS` 会把姿势拽回 rest，这是老坑）。
"""
from __future__ import annotations

import os
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
import pose_util  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OUT = OPT.get("out", "/tmp/tpose")
RES = OPT.get("res", "720x900")
VIEWS = [v.strip() for v in OPT.get("views", "front,side").split(",") if v.strip()]

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda o: len(o.data.bones))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" for m in o.modifiers)]

def clear_pose():
    """先把所有 pose bone 的 basis 清零。

    存盘件里常留着上一轮渲染的姿势（约束会把它盖住，平时看不出来）；只静音约束、
    不清 basis，出来的就是**上一轮那套姿势**——第一次渲染塌成一团就是这个原因。
    """
    for b in arm.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)


clear_pose()
if OPT.get("nomute", "0") != "1":
    for pb in arm.pose.bones:
        pose_util.mute(pb)


def aim(bone_name, target):
    """把该 pose 骨的世界朝向指到 target（单位向量），骨头位置不动。"""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return False
    mw = pb.matrix.copy()
    head = mw.to_translation()
    cur_y = (mw.to_quaternion() @ Vector((0, 1, 0))).normalized()
    q = cur_y.rotation_difference(target.normalized())
    rot = (q.to_matrix() @ mw.to_3x3()).to_4x4()
    pb.matrix = Matrix.Translation(head) @ rot
    bpy.context.view_layer.update()
    return True


if OPT.get("noaim", "0") == "1":
    pass
for side, sgn in (("L", 1.0), ("R", -1.0)) if OPT.get("noaim", "0") != "1" else ():
    for b in ("DEF-upper_arm.%s" % side, "DEF-forearm.%s" % side, "DEF-hand.%s" % side):
        aim(b, Vector((sgn, 0.0, 0.0)))

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
rw, rh = (int(x) for x in RES.lower().split("x"))
scene.render.resolution_x, scene.render.resolution_y = rw, rh
scene.render.film_transparent = False
sh = scene.display.shading
sh.light = "STUDIO"
sh.color_type = "SINGLE"
sh.single_color = (0.62, 0.62, 0.62)
sh.show_shadows = False

lo = Vector((1e9, 1e9, 1e9))
hi = Vector((-1e9, -1e9, -1e9))
for o in meshes:
    for i in range(0, len(o.data.vertices), max(1, len(o.data.vertices) // 400)):
        p = o.matrix_world @ o.data.vertices[i].co
        lo = Vector((min(lo[j], p[j]) for j in range(3)))
        hi = Vector((max(hi[j], p[j]) for j in range(3)))
zc = 0.5 * (lo.z + hi.z)
span = 1.30 * (hi.z - lo.z)

cam_data = bpy.data.cameras.new("T")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("Tcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

# 取景照抄 `pose_proof.frame`：`to_track_quat('-Z','Y')` 才是正的；手写
# `(pi/2, 0, pi)` 会连滚带翻，出图是躺着的（这一版第一次渲染就是这毛病）。
def frame(view):
    d = {"front": Vector((0, 4, 0)), "side": Vector((4, 0, 0))}[view]
    cam_data.ortho_scale = span
    cam.location = Vector((0, 0, zc)) + d
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()

os.makedirs(OUT, exist_ok=True)
for v in VIEWS:
    frame(v)
    bpy.context.view_layer.update()
    scene.render.filepath = os.path.join(OUT, "tpose_%s.png" % v)
    bpy.ops.render.render(write_still=True)
    print("SHOT", scene.render.filepath)
