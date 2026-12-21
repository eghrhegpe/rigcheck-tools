# -*- coding: utf-8 -*-
"""生成 bind_flow 完整成功链的最小真实 Blender 资产（无外部素材）。

目标不是“构造一个能过门禁的假数据”，而是提供一套几何/骨架/权重拓扑都正常的
小块资产，让真实 `bind_flow --weights reheat` 能走完：
    reheat -> audit(PASS) -> gate(OK) -> manifest

夹具刻意满足的条件（对应 bind_audit / bind_gate 口径）：
  - 骨架含 6 个 audit 姿态回退骨（DEF-f_pinky.03.R / DEF-hand.R / DEF-upper_arm.R /
    DEF-spine.003 / DEF-spine.006 / DEF-thigh.L）与 9 个 G3 死骨探针骨；
  - 部件名落在 zone_bones 白名单前缀上（body_01 / head_01 / arm_L / arm_R /
    hand_R / leg_L / leg_R），reheat 按件白名单重算后不会把四肢权重串进躯干；
  - 网格有足够顶点密度，旋转关节时能真实移动 ≥20 个顶点（G3 阈值）；
  - 附真实 Action（walk_fixture），保留 G8 clip_motion 覆盖。

用法：
  blender -b --factory-startup --python-exit-code 1 -P fixtures/make_bind_flow_pass_fixture.py -- --out /tmp/pass.blend
"""
import math
import os
import sys

import bmesh
import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "bind_flow_pass_fixture.blend")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return argv[argv.index("--out") + 1] if "--out" in argv else DEFAULT_OUT


def _mesh_box(name, bounds, cuts, primary_bone, rig):
    x0, x1, y0, y1, z0, z1 = bounds
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    bm.to_mesh(me)
    bm.free()
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name=primary_bone)
    vg.add(list(range(len(me.vertices))), 1.0, 'REPLACE')
    ob.parent = rig
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig
    return ob


def build(out_path):
    bpy.ops.wm.read_factory_settings(use_empty=True)

    ad = bpy.data.armatures.new("PassRigData")
    rig = bpy.data.objects.new("PassRig", ad)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = ad.edit_bones

    made = {}

    def bone(name, parent, head, tail, deform=True):
        b = eb.new(name)
        b.head, b.tail, b.use_deform = head, tail, deform
        if parent:
            b.parent = made[parent]
        made[name] = b
        return b

    # root 不计权重；所有带权重骨的第一级父骨都是 root（G9 对 root 子级豁免）。
    bone("root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.10), False)
    bone("DEF-spine.002", "root", (0.0, 0.0, 0.86), (0.0, 0.0, 1.08))
    bone("DEF-spine.003", "DEF-spine.002", (0.0, 0.0, 1.08), (0.0, 0.0, 1.30))
    bone("DEF-spine.004", "DEF-spine.003", (0.0, 0.0, 1.30), (0.0, 0.0, 1.48))
    bone("DEF-spine.005", "DEF-spine.004", (0.0, 0.0, 1.48), (0.0, 0.0, 1.58))
    bone("DEF-spine.006", "DEF-spine.005", (0.0, 0.0, 1.58), (0.0, 0.0, 1.78))

    for side, sx in (("L", 1.0), ("R", -1.0)):
        ax = 0.22 * sx
        ex = 0.50 * sx
        wx = 0.78 * sx
        bone("DEF-upper_arm." + side, "root", (ax, 0.0, 1.38), (ex, 0.0, 1.38))
        bone("DEF-forearm." + side, "DEF-upper_arm." + side,
             (ex, 0.0, 1.38), (wx, 0.0, 1.38))
        lx = 0.12 * sx
        bone("DEF-thigh." + side, "root", (lx, 0.0, 0.80), (lx, 0.0, 0.46))
        bone("DEF-shin." + side, "DEF-thigh." + side, (lx, 0.0, 0.46), (lx, 0.0, 0.14))
        bone("DEF-foot." + side, "DEF-shin." + side, (lx, 0.0, 0.14), (lx, 0.10 * sx, 0.08))
    bone("DEF-hand.R", "DEF-forearm.R", (-0.78, 0.0, 1.38), (-0.88, 0.0, 1.38))
    bone("DEF-f_pinky.03.R", "DEF-hand.R", (-0.88, 0.0, 1.38), (-0.98, 0.0, 1.38))

    bpy.ops.object.mode_set(mode='OBJECT')

    meshes = [
        _mesh_box("body_01", (-0.16, 0.16, -0.10, 0.10, 0.90, 1.42), 3,
                  "DEF-spine.003", rig),
        _mesh_box("head_01", (-0.12, 0.12, -0.10, 0.10, 1.58, 1.82), 2,
                  "DEF-spine.006", rig),
        _mesh_box("arm_L", (0.22, 0.78, -0.06, 0.06, 1.32, 1.44), 2,
                  "DEF-upper_arm.L", rig),
        _mesh_box("arm_R", (-0.78, -0.22, -0.06, 0.06, 1.32, 1.44), 2,
                  "DEF-upper_arm.R", rig),
        _mesh_box("hand_R", (-0.98, -0.76, -0.06, 0.06, 1.32, 1.44), 2,
                  "DEF-hand.R", rig),
        _mesh_box("leg_L", (0.06, 0.18, -0.07, 0.07, 0.12, 0.80), 3,
                  "DEF-thigh.L", rig),
        _mesh_box("leg_R", (-0.18, -0.06, -0.07, 0.07, 0.12, 0.80), 3,
                  "DEF-thigh.R", rig),
    ]

    # 真实 Action：所有变形骨都有动作，保证 G8 归属成立。
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    rig.animation_data_create()
    act = bpy.data.actions.new("walk_fixture")
    act.use_fake_user = True
    adan = rig.animation_data
    adan.action = act
    adan.action_slot = None
    bpy.ops.object.mode_set(mode='POSE')
    moving = [b.name for b in ad.bones if b.name != "root"]
    for name in moving:
        pb = rig.pose.bones[name]
        # 用 XYZ 欧拉键：bind_audit 的 clear_pose 会把骨旋转模式设回 XYZ，
        # 四元数通道在 audit 之后就失效，G8 会假 SKIP/误报 SUSPECT。
        pb.rotation_mode = "XYZ"
        for frame, angle in ((1, 0.0), (9, 0.22), (17, 0.0), (25, -0.22), (33, 0.0)):
            pb.rotation_euler = (angle, 0.0, 0.0)
            pb.keyframe_insert("rotation_euler", frame=frame)
    slots = list(getattr(act, "slots", []) or [])
    adan.action_slot = next((s for s in slots
                             if getattr(s, "identifier", "") == "OBPassRig"), None)
    bpy.ops.object.mode_set(mode='OBJECT')
    adan.action = None

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 33
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s verts=%d bones=%d parts=%d action=%s"
          % (out_path, sum(len(o.data.vertices) for o in meshes), len(ad.bones),
             len(meshes), act.name))


if __name__ == "__main__":
    build(_args())
