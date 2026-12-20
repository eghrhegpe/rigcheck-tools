# -*- coding: utf-8 -*-
"""生成 bind_gate 最小真实夹具（骨架 + 多件权重网格 + walk Action，无外部资产）。

目的：空场景只证明入口/缺骨架退出；该夹具让 G6r 刚体统计、G8 真实动作归属、
关键权重/形变读数与阶段间状态传递都能在真实 Blender 求值下被测试。
支持 `--out <path>`：python -P fixtures/make_bind_gate_fixture.py --out /tmp/g.blend
"""
import math
import os
import sys

import bmesh
import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "bind_gate_fixture.blend")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return argv[argv.index("--out") + 1] if "--out" in argv else DEFAULT_OUT


def _box(x0, x1, y0, y1, z0, z1):
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return verts, faces


def _mesh(name, bounds, weights):
    verts, faces = _box(*bounds)
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.to_mesh(me)
    bm.free()
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    for gname, w in weights:
        vg = ob.vertex_groups.new(name=gname)
        vg.add(list(range(len(me.vertices))), w, 'REPLACE')
    return ob


def build(out_path):
    bpy.ops.wm.read_factory_settings(use_empty=True)

    adata = bpy.data.armatures.new("GateRigData")
    rig = bpy.data.objects.new("GateRig", adata)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = adata.edit_bones
    specs = [
        ("root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.10), False),
        ("DEF-pelvis", "root", (0.0, 0.0, 0.90), (0.0, 0.0, 1.00), True),
        ("DEF-spine", "DEF-pelvis", (0.0, 0.0, 1.00), (0.0, 0.0, 1.20), True),
        ("DEF-upper_arm.L", "DEF-spine", (0.10, 0.0, 1.15), (0.38, 0.0, 1.15), True),
        ("DEF-forearm.L", "DEF-upper_arm.L", (0.38, 0.0, 1.15), (0.62, 0.0, 1.15), True),
        ("DEF-upper_arm.R", "DEF-spine", (-0.10, 0.0, 1.15), (-0.38, 0.0, 1.15), True),
        ("DEF-forearm.R", "DEF-upper_arm.R", (-0.38, 0.0, 1.15), (-0.62, 0.0, 1.15), True),
        ("DEF-thigh.L", "DEF-pelvis", (0.10, 0.0, 0.88), (0.10, 0.0, 0.50), True),
        ("DEF-shin.L", "DEF-thigh.L", (0.10, 0.0, 0.50), (0.10, 0.0, 0.12), True),
        ("DEF-foot.L", "DEF-shin.L", (0.10, 0.0, 0.12), (0.10, 0.12, 0.08), True),
        ("DEF-thigh.R", "DEF-pelvis", (-0.10, 0.0, 0.88), (-0.10, 0.0, 0.50), True),
        ("DEF-shin.R", "DEF-thigh.R", (-0.10, 0.0, 0.50), (-0.10, 0.0, 0.12), True),
        ("DEF-foot.R", "DEF-shin.R", (-0.10, 0.0, 0.12), (-0.10, 0.12, 0.08), True),
    ]
    made = {}
    for name, parent, head, tail, deform in specs:
        b = eb.new(name)
        b.head, b.tail, b.use_deform = head, tail, deform
        if parent:
            b.parent = made[parent]
        made[name] = b
    bpy.ops.object.mode_set(mode='OBJECT')

    body = _mesh("body", (-0.12, 0.12, -0.08, 0.08, 0.90, 1.20),
                 [("DEF-pelvis", 0.5), ("DEF-spine", 0.5)])
    arm_l = _mesh("arm_L", (0.10, 0.62, -0.03, 0.03, 1.12, 1.18),
                  [("DEF-upper_arm.L", 0.5), ("DEF-forearm.L", 0.5)])
    arm_r = _mesh("arm_R", (-0.62, -0.10, -0.03, 0.03, 1.12, 1.18),
                  [("DEF-upper_arm.R", 0.5), ("DEF-forearm.R", 0.5)])
    leg_l = _mesh("leg_L", (0.07, 0.13, -0.04, 0.04, 0.10, 0.88),
                  [("DEF-thigh.L", 0.5), ("DEF-shin.L", 0.5)])
    leg_r = _mesh("leg_R", (-0.13, -0.07, -0.04, 0.04, 0.10, 0.88),
                  [("DEF-thigh.R", 0.5), ("DEF-shin.R", 0.5)])
    # 小型刚性挂件：26v 单骨全权重，几何最大边 40mm (≤0.10H) → G6r 配件尺度豁免，
    # raw(strict) 仍记为 FAIL，策略判词 WARN；同时验证豁免前后分子/分母守恒。
    charm = _mesh("charm", (-0.02, 0.02, -0.12, -0.08, 1.04, 1.08),
                  [("DEF-pelvis", 1.0)])
    all_meshes = (body, arm_l, arm_r, leg_l, leg_r, charm)
    for ob in all_meshes:
        mod = ob.modifiers.new("Armature", 'ARMATURE')
        mod.object = rig

    # 真实 Action：挂在 GateRig 的 OBGateRig slot，全部变形骨都有动作，保证 G8 归属成立。
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    rig.animation_data_create()
    act = bpy.data.actions.new("walk_fixture")
    act.use_fake_user = True
    ad = rig.animation_data
    ad.action = act
    ad.action_slot = None
    bpy.ops.object.mode_set(mode='POSE')
    moving = ["DEF-pelvis", "DEF-spine", "DEF-upper_arm.L", "DEF-forearm.L",
              "DEF-upper_arm.R", "DEF-forearm.R", "DEF-thigh.L", "DEF-shin.L",
              "DEF-foot.L", "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"]
    for name in moving:
        pb = rig.pose.bones[name]
        pb.rotation_mode = "QUATERNION"
        for frame, angle in ((1, 0.0), (9, 0.25), (17, 0.0), (25, -0.25), (33, 0.0)):
            pb.rotation_quaternion = (math.cos(angle / 2.0), math.sin(angle / 2.0), 0.0, 0.0)
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    pelvis = rig.pose.bones["DEF-pelvis"]
    for frame, z in ((1, 0.0), (17, 0.03), (33, 0.0)):
        pelvis.location = (0.0, 0.0, z)
        pelvis.keyframe_insert("location", frame=frame)
    slots = list(getattr(act, "slots", []) or [])
    ad.action_slot = next((s for s in slots
                           if getattr(s, "identifier", "") == "OBGateRig"), None)
    bpy.ops.object.mode_set(mode='OBJECT')
    ad.action = None

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 33
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s verts=%d bones=%d action=%s slots=%s"
          % (out_path, sum(len(o.data.vertices) for o in all_meshes),
             len(adata.bones), act.name, [getattr(s, "identifier", "?") for s in slots]))


if __name__ == "__main__":
    build(_args())