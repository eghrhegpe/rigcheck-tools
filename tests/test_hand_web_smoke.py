# -*- coding: utf-8 -*-
"""hand_web_blend / hand_web_cut / hand_accept / joint_ring / follow 真实 Blender 冒烟。

用法：blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_web_smoke.py
纯 Python 环境会被 testrun 识别为 needs bpy 跳过。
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

import hand.hand_accept as ha  # noqa: E402
import hand.hand_follow as hf  # noqa: E402
import hand.hand_joint_ring as hj  # noqa: E402
import hand.hand_stub_del as hsd  # noqa: E402
import hand.hand_stub_mound as hsm  # noqa: E402
import hand.hand_web_blend as hwb  # noqa: E402
import hand.hand_web_cut as hwc  # noqa: E402


def _build_fixture(ring_z=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm_data = bpy.data.armatures.new("RigData")
    arm = bpy.data.objects.new("Rig", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    def add_bone(name, head, tail, parent=None):
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
        if parent is not None:
            b.parent = parent
        return b

    hand = add_bone("DEF-hand.R", (0, 0, 0.0), (0, 0, 0.02))
    for fi, cx in enumerate((-0.03, 0.0, 0.03), start=1):
        b1 = add_bone("DEF-f%d.01.R" % fi, (cx, 0, 0.0), (cx, 0, 0.04), hand)
        b2 = add_bone("DEF-f%d.02.R" % fi, (cx, 0, 0.04), (cx, 0, 0.08), b1)
        add_bone("DEF-f%d.03.R" % fi, (cx, 0, 0.08), (cx, 0, 0.12), b2)
    bpy.ops.object.mode_set(mode="OBJECT")

    verts, faces = [], []
    rings = []  # rings[fi][z_idx] -> 8 vertex indices
    for fi, cx in enumerate((-0.03, 0.0, 0.03)):
        fri = []
        for z in (ring_z or (0.0, 0.02, 0.04, 0.06, 0.08, 0.10, 0.12)):
            ring = []
            for j in range(8):
                a = 2 * math.pi * j / 8
                ring.append(len(verts))
                verts.append((cx + 0.008 * math.cos(a), 0.008 * math.sin(a), z))
            fri.append(ring)
        for zi in range(len(fri) - 1):
            for j in range(8):
                a, b = fri[zi][j], fri[zi][(j + 1) % 8]
                c, d = fri[zi + 1][(j + 1) % 8], fri[zi + 1][j]
                faces.append((a, b, c, d))
        rings.append(fri)

    # 两条跨指蹼桥面（f1↔f2、f2↔f3），应被 hand_web_cut 切掉
    for fi in (0, 1):
        faces.append((rings[fi][1][0], rings[fi + 1][1][4],
                      rings[fi + 1][2][4], rings[fi][2][0]))

    mesh = bpy.data.meshes.new("arm_R_mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ob = bpy.data.objects.new("arm_R", mesh)
    bpy.context.collection.objects.link(ob)
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm

    for fi in range(3):
        for bone, zlo, zhi in (("01", 0.0, 0.04), ("02", 0.04, 0.08), ("03", 0.08, 0.13)):
            vg = ob.vertex_groups.new(name="DEF-f%d.%s.R" % (fi + 1, bone))
            idx = [vi for ring in rings[fi] for vi in ring
                   if zlo - 1e-9 <= verts[vi][2] < zhi - 1e-9]
            vg.add(idx, 1.0, "REPLACE")
    vg = ob.vertex_groups.new(name="DEF-hand.R")
    vg.add(list(range(len(verts))), 1.0, "REPLACE")
    return arm, ob


def _check_blend(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "blend.json")
    rc = hwb.main(["--", "--side", "R", "--rounds", "2", "--curl", "20,20,20", "--json", jp])
    assert rc == 0, rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["rounds"] == 2 and data["region"] > 0, data
    assert "before" in data and "after" in data, data
    assert "all_p95" in data["before"] and "all_p95" in data["after"], data


def _check_cut(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "cut.json")
    rc = hwc.main(["--", "--side", "R", "--curl", "20,20,20", "--json", jp])
    assert rc in (0, 1), rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["faces_killed"] == 2, data
    assert data["faces_after"] == data["faces_before"] - 2, data
    assert data["curl"] == [20.0, 20.0, 20.0]
    assert data["verdict"] in ("PASS", "FAIL")


def _check_accept(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "accept.json")
    rc = ha.main(["--", "--side", "R", "--expect", "3", "--curl", "20,20,20",
                  "--web-max", "99", "--p95-max", "99", "--json", jp])
    assert rc in (0, 1), rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    block = data["sides"]["R"]
    assert [r["row"] for r in block["rows"]] == ha.ROWS, block
    assert data["verdict"] in ("PASS", "PASS-WARN", "FAIL")


def _check_joint_ring(out):
    arm, ob = _build_fixture(ring_z=(0.0, 0.03, 0.05, 0.07, 0.09, 0.12))
    jp = os.path.join(out, "joint_ring.json")
    rc = hj.main(["--", "--side", "R", "--cuts", "2", "--half-window", "0.02",
                  "--curl", "20,20,20", "--json", jp])
    assert rc in (0, 1), rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["joints"] == 6, data
    assert data["edges_selected"] == 48, data
    assert data["verts_after"] > data["verts_before"], data
    assert data["weighted_after"] > data["verts_before"] * 0.5, data
    assert data["verdict"] in ("PASS", "FAIL")


def _check_follow(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "follow.json")
    rc = hf.main(["--", "--side", "R", "--deg", "30", "--grasp-deg", "20", "--json", jp])
    assert rc in (0, 1), rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["regions"] == {".01": 48, ".02": 48, ".03": 72}, data
    for k in ("follow_down", "follow_up", "self_mm", "grasp_ratio", "verdict"):
        assert k in data, data
    assert data["verdict"] == "FAIL" or data["verdict"].startswith(("OK", "WARN")), data


def _check_stub_mound(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "stub_mound.json")
    rc = hsm.main(["--", "--side", "R", "--part", "arm_R", "--expect", "2", "--json", jp])
    assert rc == 0, rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["tips_before"] >= 3, data
    assert data["stub_verts"] > 0 and data["guard"]["verdict"] in ("PASS", "FAIL"), data


def _check_stub_del(out):
    arm, ob = _build_fixture()
    jp = os.path.join(out, "stub_del.json")
    rc = hsd.main(["--", "--side", "R", "--part", "arm_R", "--expect", "2", "--json", jp])
    assert rc == 0, rc
    with open(jp, encoding="utf-8") as f:
        data = json.load(f)
    assert data["faces_deleted"] > 0 and data["ring_verts"] >= 6, data
    assert data["verts"][1] < data["verts"][0], data


def main():
    with tempfile.TemporaryDirectory(prefix="hand_web_smoke_") as out:
        _check_blend(out)
        _check_cut(out)
        _check_accept(out)
        _check_joint_ring(out)
        _check_follow(out)
        _check_stub_mound(out)
        _check_stub_del(out)
    print("TEST hand_web smoke PASS")
    return 0


if __name__ == "__main__":
    main()