# -*- coding: utf-8 -*-
"""生成多骨架连续审计的真实 Blender 夹具（两套独立 Armature，骨名故意相同）。

在 `make_bind_flow_pass_fixture.py` 的单骨架 PassRig 基础上复制出 ArmA / ArmB：
  - 两套骨架各自有 18 根同名骨与 7 个独立网格（modifiers 指向各自骨架）；
  - 骨名相同是刻意的：如果姿态快照只按骨名恢复、或选错骨架，跨骨架污染会立刻显形；
  - 体型/拓扑保持与 PassRig 一致，bind_audit 可正常完成权重/串扰/拉伸等真实检测。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_multi_arm_audit_fixture.py -- --out /tmp/multi_arm.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "multi_arm_audit_fixture.blend")


def build(out_path):
    # 复用单骨架生成器（几何、权重、骨名、Action 全部沿用，避免第二套夹具漂移）
    base.build(out_path)

    arm_a = bpy.data.objects["PassRig"]
    arm_a.name = "ArmA"
    arm_a.data.name = "ArmAData"
    meshes_a = [o for o in bpy.context.scene.objects if o.type == "MESH"]

    arm_b = arm_a.copy()
    arm_b.data = arm_a.data.copy()
    arm_b.name = "ArmB"
    arm_b.data.name = "ArmBData"
    bpy.context.scene.collection.objects.link(arm_b)
    if arm_b.animation_data is not None:
        arm_b.animation_data_clear()

    for ma in meshes_a:
        mb = ma.copy()
        mb.data = ma.data.copy()
        mb.name = ma.name + "_B"
        mb.data.name = ma.data.name + "_B"
        bpy.context.scene.collection.objects.link(mb)
        mb.parent = arm_b
        for mod in mb.modifiers:
            if mod.type == "ARMATURE":
                mod.object = arm_b

    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=2 meshes=%d bones=%d"
          % (out_path, len(meshes_a) * 2, len(arm_a.data.bones)))


if __name__ == "__main__":
    build(_args())