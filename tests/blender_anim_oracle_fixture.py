# -*- coding: utf-8 -*-
"""blender_anim_oracle_fixture.py — 生成自包含单帧尖峰合成夹具（独立 Oracle 用）。

物理事实（不依赖项目测量代码）：
  - 一条 100mm 边（沿 Z），骨骼局部 Y 缩放驱动顶点；
  - 仅 action frame 3 把骨骼 scale.y 设为 1.2 → 边长 120mm，delta=20mm，ratio=1.2；
  - 其余帧 100mm，零形变；
  - 网格高度 100mm → probe gate=0.9mm。

用法：
  blender -b --factory-startup -P tests/blender_anim_oracle_fixture.py -- <outdir>
输出：<outdir>/oracle_spike.blend, <outdir>/oracle_spike.glb
"""
from __future__ import annotations

import math
import os
import sys


def main():
    import bpy
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        raise SystemExit("usage: ... -- <outdir>")
    outdir = os.path.abspath(argv[0])
    os.makedirs(outdir, exist_ok=True)
    blend_path = os.path.join(outdir, "oracle_spike.blend")
    glb_path = os.path.join(outdir, "oracle_spike.glb")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24

    # 单骨骨架：骨沿 +Z，局部 Y 即骨长方向
    arm_data = bpy.data.armatures.new("OracleRig")
    arm = bpy.data.objects.new("OracleRig", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones.new("Bone")
    eb.head = (0.0, 0.0, 0.0)
    eb.tail = (0.0, 0.0, 0.1)
    bpy.ops.object.mode_set(mode="POSE")

    # 网格：v0/v1 构成 100mm 边；v2 仅用于保证包围盒高度=100mm（gate 非零）
    mesh = bpy.data.meshes.new("OracleMesh")
    mesh.from_pydata([(0.0, 0.0, 0.0), (0.0, 0.0, 0.1), (0.05, 0.0, 0.05)],
                     [(0, 1), (1, 2), (2, 0)], [(0, 1, 2)])
    mesh.update()
    ob = bpy.data.objects.new("OracleMesh", mesh)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name="Bone")
    vg.add([0, 1, 2], 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm

    # Action：仅第 3 帧注入 20% 边长尖峰
    pb = arm.pose.bones["Bone"]
    arm.animation_data_create()
    act = bpy.data.actions.new("spike")
    act.use_fake_user = True
    arm.animation_data.action = act
    arm.animation_data.action_slot = None
    for f in (1, 2, 3, 4, 5):
        pb.scale = (1.0, 1.2 if f == 3 else 1.0, 1.0)
        pb.keyframe_insert("scale", frame=f)
    arm.animation_data.action = None

    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # GLB：挂 NLA strip 后导出动画（不写回 blend，保持 probe 用直接 Action）
    ad = arm.animation_data
    tr = ad.nla_tracks.new()
    tr.name = "spike"
    st = tr.strips.new("spike", 1, act)
    st.frame_start = 1.0
    st.frame_end = 5.0
    st.action_frame_start = 1.0
    st.action_frame_end = 5.0
    st.scale = 1.0
    ad.action = None
    kwargs = dict(filepath=glb_path, export_format="GLB", export_animations=True)
    try:
        bpy.ops.export_scene.gltf(**kwargs, export_animation_mode="ACTIONS")
    except TypeError:
        bpy.ops.export_scene.gltf(**kwargs)
    print("ORACLE_FIXTURE_BUILT", blend_path, glb_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
