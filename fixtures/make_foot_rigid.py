# -*- coding: utf-8 -*-
"""生成 test_foot_rigid 的最小 blend 夹具（约 100 顶点，无外部资产）。

骨架：foot_ik.L（控制器，不形变）→ DEF-foot.L（形变骨，子级）。
网格：0.1×0.3×0.08 m 的方块壳，全部顶点权重 1.0 绑 DEF-foot.L。
判据「整脚挪 40mm 后足区残差」在这种纯刚体上应≈0，fixture 只证明探针链路活着，
不代表任何真实资产的刚性水平。

用法：python -P make_foot_rigid.py     （bpy 5.x wheel 即可，无需 Blender GUI）
产出：foot_rigid.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "foot_rigid.blend")


def box_surface(nx=4, ny=8):
    """六个面各铺 nx×ny 网格，返回 (verts, faces)。面之间共享顶点，避免重复。"""
    hx, hy, hz = 0.05, 0.15, 0.04
    idx, verts, faces = {}, [], []

    def vid(p):
        k = tuple(round(c, 5) for c in p)
        if k not in idx:
            idx[k] = len(verts)
            verts.append(p)
        return idx[k]

    planes = [
        ((0, 0, 1), hz), ((0, 0, -1), hz),
        ((1, 0, 0), hx), ((1, 0, 0), -hx),
        ((0, 1, 0), hy), ((0, 1, 0), -hy),
    ]
    for axis, off in planes:
        a1 = (axis[1], axis[2], axis[0])  # 任取两个正交方向
        a2 = (axis[2], axis[0], axis[1])
        for i in range(nx):
            for j in range(ny):
                quad = []
                for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    u = -1 + 2.0 * (i + di) / nx
                    v = -1 + 2.0 * (j + dj) / ny
                    p = [axis[k] * off + a1[k] * u + a2[k] * v for k in range(3)]
                    p = [p[0] * hx / max(abs(axis[0]), 1e-9) if axis[0] else p[0],
                         p[1] * hy / max(abs(axis[1]), 1e-9) if axis[1] else p[1],
                         p[2] * hz / max(abs(axis[2]), 1e-9) if axis[2] else p[2]]
                    quad.append(vid(p))
                if len(set(quad)) == 4:
                    faces.append(tuple(quad))
    return verts, faces


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm_data = bpy.data.armatures.new("fixture_rig")
    rig = bpy.data.objects.new("fixture_rig", arm_data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm_data.edit_bones
    ik = eb.new("foot_ik.L")
    ik.head, ik.tail, ik.use_deform = (0, 0, 0.04), (0, 0.2, 0.04), False
    foot = eb.new("DEF-foot.L")
    foot.head, foot.tail, foot.use_deform = (0, 0, 0.04), (0, 0.15, 0.02), True
    foot.parent = ik
    bpy.ops.object.mode_set(mode='OBJECT')

    verts, faces = box_surface()
    me = bpy.data.meshes.new("foot_shell")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("foot_shell", me)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name="DEF-foot.L")
    vg.add(list(range(len(verts))), 1.0, 'REPLACE')
    mod = ob.modifiers.new("Armature", 'ARMATURE')
    mod.object = rig

    bpy.context.view_layer.update()
    print("FIXTURE verts=%d faces=%d bones=%d" % (len(verts), len(faces), len(arm_data.bones)))
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("WROTE", OUT, os.path.getsize(OUT))


if __name__ == "__main__":
    build()
