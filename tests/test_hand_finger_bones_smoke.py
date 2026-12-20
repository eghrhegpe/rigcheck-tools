# -*- coding: utf-8 -*-
"""hand_finger_bones 真实 Blender 冒烟：合成三指手网格跑通建骨/权重/自验/JSON。

用法：blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_finger_bones_smoke.py
不依赖外置 blend；纯 Python 环境会被 testrun 识别为 needs bpy 跳过。
"""
import json
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

from hand import hand_finger_bones as hb  # noqa: E402


def _build_fixture():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm_data = bpy.data.armatures.new("RigData")
    arm = bpy.data.objects.new("Rig", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bone = arm_data.edit_bones.new("DEF-hand.R")
    bone.head = Vector((0, 0, -0.02))
    bone.tail = Vector((0, 0, 0.02))
    bpy.ops.object.mode_set(mode="OBJECT")

    verts, edges = [], []
    palm_rings = []
    for z, rx, ry in ((-0.01, 0.055, 0.022), (0.0, 0.045, 0.018)):
        ring = []
        for i in range(12):
            a = 2 * math.pi * i / 12
            ring.append(len(verts))
            verts.append((rx * math.cos(a), ry * math.sin(a), z))
        palm_rings.append(ring)
    for i in range(12):
        edges.append((palm_rings[0][i], palm_rings[0][(i + 1) % 12]))
        edges.append((palm_rings[1][i], palm_rings[1][(i + 1) % 12]))
        edges.append((palm_rings[0][i], palm_rings[1][i]))

    for cx in (-0.03, 0.0, 0.03):
        prev, first = None, None
        for z in (0.0, 0.02, 0.04, 0.06, 0.08, 0.10):
            ring = []
            for i in range(8):
                a = 2 * math.pi * i / 8
                ring.append(len(verts))
                verts.append((cx + 0.008 * math.cos(a), 0.008 * math.sin(a), z))
            for i in range(8):
                edges.append((ring[i], ring[(i + 1) % 8]))
            if prev:
                for i in range(8):
                    edges.append((prev[i], ring[i]))
            else:
                first = ring
            prev = ring
        tip = len(verts)
        verts.append((cx, 0.0, 0.13))
        for i in range(8):
            edges.append((prev[i], tip))
        edges.append((first[0], palm_rings[1][0]))

    mesh = bpy.data.meshes.new("arm_R_mesh")
    mesh.from_pydata(verts, edges, [])
    mesh.update()
    ob = bpy.data.objects.new("arm_R", mesh)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name="DEF-hand.R")
    vg.add(list(range(len(verts))), 1.0, "REPLACE")
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm
    return arm


def main():
    arm = _build_fixture()
    with tempfile.TemporaryDirectory(prefix="hand_finger_bones_") as out:
        jp = os.path.join(out, "out.json")
        rc = hb.main(["--side", "R", "--merge", "0.010", "--json", jp])
        assert rc is None, rc
        with open(jp, encoding="utf-8") as f:
            data = json.load(f)
        assert data["side"] == "R"
        assert len(data["tubes"]) >= 3, data
        assert len(data["bones"]) == 3 * len(data["tubes"]), data
        assert all(t["verts"] >= 20 for t in data["tubes"]), data
        actual = {b.name for b in arm.data.bones} - {"DEF-hand.R"}
        assert set(data["bones"]) == actual, (sorted(data["bones"]), sorted(actual))
    print("TEST hand_finger_bones smoke PASS")
    return 0


if __name__ == "__main__":
    main()