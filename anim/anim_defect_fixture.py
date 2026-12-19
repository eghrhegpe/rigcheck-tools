# -*- coding: utf-8 -*-
"""anim_defect_fixture.py — 生成自包含单帧尖峰合成夹具（可参数化缺陷注入）。

物理事实（不依赖项目测量代码）：
  - 一条 rest_mm（默认 100mm）边沿 +Z，骨骼局部 Y 缩放驱动顶点；
  - 仅 spike_frame（默认 action frame 3）把边长放大 amplitude_mm（默认 20mm）；
  - 其余帧保持 rest_mm，零形变；
  - 网格高度 rest_mm → probe gate 随高度变化。

用法：
  blender -b --factory-startup -P anim/anim_defect_fixture.py -- <outdir> \
      [--name defect] [--rest-mm 100] [--amplitude-mm 20] [--spike-frame 3] [--frames 5]
输出：<outdir>/<name>.blend, <outdir>/<name>.glb
"""
from __future__ import annotations

import math
import os
import sys


def main():
    import bpy
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        raise SystemExit("usage: ... -- <outdir> [--name NAME] [--rest-mm 100] [--amplitude-mm 20] [--spike-frame 3] [--frames 5]")
    outdir = os.path.abspath(argv[0])

    def opt(flag, default):
        return argv[argv.index(flag) + 1] if flag in argv else default

    name = str(opt("--name", "oracle_spike"))
    rest_mm = float(opt("--rest-mm", 100.0))
    amplitude_mm = float(opt("--amplitude-mm", 20.0))
    spike_frame = int(opt("--spike-frame", 3))
    frame_count = int(opt("--frames", 5))
    if rest_mm <= 0 or amplitude_mm < 0 or frame_count < 1 or not (1 <= spike_frame <= frame_count):
        raise SystemExit("invalid fixture parameters")
    os.makedirs(outdir, exist_ok=True)
    blend_path = os.path.join(outdir, f"{name}.blend")
    glb_path = os.path.join(outdir, f"{name}.glb")
    rest_m = rest_mm / 1000.0
    spike_scale = (rest_mm + amplitude_mm) / rest_mm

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
    eb.tail = (0.0, 0.0, rest_m)
    bpy.ops.object.mode_set(mode="POSE")

    # 网格：v0/v1 构成 rest_mm 边；v2 仅用于保证包围盒高度=rest_mm（gate 非零）
    mesh = bpy.data.meshes.new("OracleMesh")
    mesh.from_pydata([(0.0, 0.0, 0.0), (0.0, 0.0, rest_m), (0.05, 0.0, rest_m * 0.5)],
                     [(0, 1), (1, 2), (2, 0)], [(0, 1, 2)])
    mesh.update()
    ob = bpy.data.objects.new("OracleMesh", mesh)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name="Bone")
    vg.add([0, 1, 2], 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm

    # Action：仅 spike_frame 注入 amplitude_mm 的边长尖峰
    pb = arm.pose.bones["Bone"]
    arm.animation_data_create()
    act = bpy.data.actions.new("spike")
    act.use_fake_user = True
    arm.animation_data.action = act
    arm.animation_data.action_slot = None
    for f in range(1, frame_count + 1):
        pb.scale = (1.0, spike_scale if f == spike_frame else 1.0, 1.0)
        pb.keyframe_insert("scale", frame=f)
    arm.animation_data.action = None

    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # GLB：挂 NLA strip 后导出动画（不写回 blend，保持 probe 用直接 Action）
    ad = arm.animation_data
    tr = ad.nla_tracks.new()
    tr.name = "spike"
    st = tr.strips.new("spike", 1, act)
    st.frame_start = 1.0
    st.frame_end = float(frame_count)
    st.action_frame_start = 1.0
    st.action_frame_end = float(frame_count)
    st.scale = 1.0
    ad.action = None
    kwargs = dict(filepath=glb_path, export_format="GLB", export_animations=True)
    try:
        bpy.ops.export_scene.gltf(**kwargs, export_animation_mode="ACTIONS")
    except TypeError:
        bpy.ops.export_scene.gltf(**kwargs)
    print("DEFECT_FIXTURE_BUILT", blend_path, glb_path, "rest_mm=", rest_mm, "amplitude_mm=", amplitude_mm, "spike_frame=", spike_frame)
    return 0


if __name__ == "__main__":
    sys.exit(main())
