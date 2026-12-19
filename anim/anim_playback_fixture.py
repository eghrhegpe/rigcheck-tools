# -*- coding: utf-8 -*-
"""anim_playback_fixture.py — 生成 playback 缺陷注入用合成角色（手臂/腿分区 + 3 段动作）。

用法：
  blender -b --factory-startup -P anim/anim_playback_fixture.py -- <outdir> [--name play_fixture]
输出：<outdir>/<name>.blend
动作：
  clean_play  —— 手臂 + 腿都动，脚 z 有抬升 → PLAYS
  dead        —— 全骨常量键 → DEAD
  arms_only   —— 手臂动，腿骨打了常量键（有腿通道但腿不动）→ ARMS_ONLY
  no_lift     —— 腿水平平移、脚 z 不变 → NO_LIFT
  no_bind     —— 动作含动画但 slot 不属于骨架 → NO_BIND
"""
from __future__ import annotations

import math
import os
import sys


def main():
    import bpy
    from mathutils import Quaternion, Vector

    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        raise SystemExit("usage: ... -- <outdir> [--name NAME]")
    outdir = os.path.abspath(argv[0])
    name = argv[argv.index("--name") + 1] if "--name" in argv else "play_fixture"
    os.makedirs(outdir, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24

    adata = bpy.data.armatures.new("PlayRig")
    arm = bpy.data.objects.new("PlayRig", adata)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = adata.edit_bones.new("thigh.L")
    eb.head = (0.0, 0.0, 0.5)
    eb.tail = (0.0, 0.0, 0.3)
    eb2 = adata.edit_bones.new("foot.L")
    eb2.head = (0.0, 0.0, 0.1)
    eb2.tail = (0.0, 0.1, 0.1)
    eb2.parent = eb
    eb3 = adata.edit_bones.new("upper_arm.L")
    eb3.head = (0.1, 0.0, 0.8)
    eb3.tail = (0.1, 0.0, 0.6)
    bpy.ops.object.mode_set(mode="POSE")

    # 4 个顶点：2 个腿区（thigh.L / foot.L），2 个臂区（upper_arm.L）；刚性权重 1.0
    verts = [(-0.05, 0.0, 0.45), (0.05, 0.0, 0.45), (0.05, 0.0, 0.15), (-0.05, 0.0, 0.15),
             (0.15, 0.0, 0.75), (0.15, 0.0, 0.65)]
    faces = [(0, 1, 2, 3), (4, 5, 2, 1)]
    mesh = bpy.data.meshes.new("PlayMesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ob = bpy.data.objects.new("PlayMesh", mesh)
    bpy.context.collection.objects.link(ob)
    vg_thigh = ob.vertex_groups.new(name="thigh.L")
    vg_foot = ob.vertex_groups.new(name="foot.L")
    vg_arm = ob.vertex_groups.new(name="upper_arm.L")
    vg_thigh.add([0, 1], 1.0, "REPLACE")
    vg_foot.add([2, 3], 1.0, "REPLACE")
    vg_arm.add([4, 5], 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm

    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"

    arm.animation_data_create()

    def make_action(act_name, keys, locs=None):
        """keys: {bone: [(frame, rx, rz)]}；locs: {bone: [(frame, (x,y,z))]}。"""
        act = bpy.data.actions.new(act_name)
        act.use_fake_user = True
        arm.animation_data.action = act
        arm.animation_data.action_slot = None
        for bone, seq in keys.items():
            pb = arm.pose.bones[bone]
            for f, rx, rz in seq:
                q = Quaternion((1, 0, 0), rx) @ Quaternion((0, 0, 1), rz)
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f)
        for bone, seq in (locs or {}).items():
            pb = arm.pose.bones[bone]
            for f, loc in seq:
                pb.location = loc
                pb.keyframe_insert("location", frame=f)
        arm.animation_data.action = None
        return act

    identity = [(1, 0.0, 0.0), (10, 0.0, 0.0)]
    # 干净：腿绕局部 X 摆动、脚 z 随父骨产生明显变化；手臂也摆动
    make_action("clean_play", {
        "thigh.L": [(1, 0.0, 0.0), (6, math.radians(35.0), 0.0), (10, 0.0, 0.0)],
        "upper_arm.L": [(1, 0.0, 0.0), (6, math.radians(40.0), 0.0), (10, 0.0, 0.0)],
    })
    make_action("dead", {"thigh.L": identity, "upper_arm.L": identity})
    make_action("arms_only", {
        "thigh.L": identity,
        "upper_arm.L": [(1, 0.0, 0.0), (6, math.radians(40.0), 0.0), (10, 0.0, 0.0)],
    })
    # no_lift：整个腿水平平移（location 键），脚 z 高度不变 → 有腿通道但脚不离地
    make_action("no_lift", {
        "upper_arm.L": identity,
    }, locs={
        "thigh.L": [(1, (0.0, 0.0, 0.0)), (6, (0.06, 0.0, 0.0)), (10, (0.0, 0.0, 0.0))],
    })

    # no_bind：动作本身有位移，但 slot 标识符改为不属于 PlayRig 且存在多个 slot，
    # bind_action 必须返回 None → anim_playback 判 NO_BIND（不得误当成 PLAYS/DEAD）。
    nb = make_action("no_bind", {
        "thigh.L": [(1, 0.0, 0.0), (6, math.radians(35.0), 0.0), (10, 0.0, 0.0)],
        "upper_arm.L": [(1, 0.0, 0.0), (6, math.radians(40.0), 0.0), (10, 0.0, 0.0)],
    })
    if len(nb.slots):
        nb.slots[0].identifier = "OBGhostRig"
        try:
            nb.slots.new(id_type="OBJECT", name="CameraGhost")
        except Exception:
            pass

    # 确保有活动 action 供 Blender 保存后 animation_data 有效（不设置 action，避免残留绑定）
    arm.animation_data.action = None
    blend = os.path.join(outdir, f"{name}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    print("PLAYBACK_FIXTURE_BUILT", blend)
    return 0


if __name__ == "__main__":
    sys.exit(main())
