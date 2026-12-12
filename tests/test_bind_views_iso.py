"""bind_views 的局部性：按件名隔离 / 按骨权重切局部网（单件资产唯一可行的隔离）。"""
try:  # bpy 是 Blender 侧运行时：干净 runner / 本机没装时 discover 记 SKIP（真跑见 ci.yml bpy-bind）
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import unittest

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import bpy

from bind import bind_views


def _scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ad = bpy.data.armatures.new("A")
    arm = bpy.data.objects.new("A", ad)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    sp = ad.edit_bones.new("DEF-spine")     # 撑起骨架高度，否则 0.2 长的臂骨会被当成跨半身
    sp.head, sp.tail = (0, 0, 0.0), (0, 0, 1.0)
    for name in ("DEF-upper_arm.R", "DEF-thigh.R"):
        b = ad.edit_bones.new(name)
        b.head = (0, 0, 1.0)
        b.tail = (0.2, 0, 1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    # 两团：左半顶点归手臂，右半归大腿，中间用一条边把两团连起来（测「留一圈邻接」）
    verts = [(-0.2, 0, 1.0), (-0.1, 0, 1.0), (-0.2, 0, 0.9), (0.0, 0, 1.0),
             (0.2, 0, 1.0), (0.1, 0, 1.0), (0.2, 0, 0.9), (0.3, 0, 1.0)]
    faces = [(0, 1, 2), (4, 5, 6)]
    me = bpy.data.meshes.new("M")
    me.from_pydata(verts, [(3, 4)], faces)
    ob = bpy.data.objects.new("Body", me)
    bpy.context.scene.collection.objects.link(ob)
    g1 = ob.vertex_groups.new(name="DEF-upper_arm.R")
    g1.add([0, 1, 2, 3], 1.0, "REPLACE")
    g2 = ob.vertex_groups.new(name="DEF-thigh.R")
    g2.add([4, 5, 6, 7], 1.0, "REPLACE")
    return arm, ob


class IsoBoneTest(unittest.TestCase):
    def setUp(self):
        self.arm, self.ob = _scene()

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_crop_keeps_only_target_weights_plus_ring(self):
        keep = bind_views._crop_by_bones([self.ob], ["DEF-upper_arm.R"])
        self.assertEqual(len(keep), 1)
        iso = keep[0]
        self.assertTrue(self.ob.hide_render, "原件必须被隐藏，否则两件叠着渲")
        names = {g.name for g in iso.vertex_groups}
        self.assertIn("DEF-upper_arm.R", names)
        # 顶点 3 是唯一连到另一团的桥，留一圈邻接必须带上它
        self.assertLess(len(iso.data.vertices), len(self.ob.data.vertices))
        self.assertGreaterEqual(len(iso.data.vertices), 4)

    def test_crop_without_matching_weights_returns_empty(self):
        self.assertEqual(bind_views._crop_by_bones([self.ob], ["DEF-hand.L"]), [])

    def test_isolate_by_part_name_hides_others(self):
        second = self.ob.copy()
        second.data = self.ob.data.copy()
        second.name = "Hair"
        bpy.context.scene.collection.objects.link(second)
        keep = bind_views._isolate([self.ob, second], {"isolate": "Hair"})
        self.assertEqual([m.name for m in keep], ["Hair"])
        self.assertTrue(self.ob.hide_render)
        self.assertFalse(second.hide_render)




class BoneOverlayTest(unittest.TestCase):
    def setUp(self):
        self.arm, self.ob = _scene()

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_overlay_makes_stick_and_two_joints_per_bone(self):
        sticks, joints = bind_views._bone_overlay(self.arm, ["DEF-upper_arm.R"])
        self.assertEqual(len(sticks), 1)
        self.assertEqual(len(joints), 2, "每根骨要两端各一个关节球，只画 head 看不出骨长")
        self.assertIsNotNone(sticks[0][1].data.color_attributes.get("heat"),
                             "热力模式是 VERTEX 上色，骨必须自带顶点色否则渲成黑")

    def test_place_overlay_follows_pose(self):
        sticks, joints = bind_views._bone_overlay(self.arm, ["DEF-upper_arm.R"])
        from mathutils import Vector
        bind_views._place_overlay(sticks, joints, self.arm, Vector((0, -1, 0)), push=0.0)
        q0 = sticks[0][1].matrix_world.to_quaternion().copy()
        bpy.context.view_layer.objects.active = self.arm
        bpy.ops.object.mode_set(mode="POSE")
        pb = self.arm.pose.bones["DEF-upper_arm.R"]
        pb.rotation_mode = "XYZ"
        pb.rotation_euler.x = 0.6   # 骨的局部 Y 就是骨轴（绕 Y 是 roll），要转向得用 X
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.update()
        bind_views._place_overlay(sticks, joints, self.arm, Vector((0, -1, 0)), push=0.0)
        q1 = sticks[0][1].matrix_world.to_quaternion()
        self.assertGreater((q0.rotation_difference(q1)).angle, 0.3,
                           "摆骨后棍子必须跟着转，否则叠加图和实际骨架脱节")


class SuspectBoneTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        ad = bpy.data.armatures.new("A")
        self.arm = bpy.data.objects.new("A", ad)
        bpy.context.scene.collection.objects.link(self.arm)
        bpy.context.view_layer.objects.active = self.arm
        bpy.ops.object.mode_set(mode="EDIT")
        ok = ad.edit_bones.new("DEF-upper_arm.L")
        ok.head, ok.tail = (0, 0, 0.8), (0.1, 0, 0.8)
        bad = ad.edit_bones.new("DEF-breast.L")
        bad.head, bad.tail = (0, 0, 0.7), (0, 0, 1.4)   # 0.7H 跨半身
        bpy.ops.object.mode_set(mode="OBJECT")

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_suspect_bone_not_drawn(self):
        sticks, joints = bind_views._bone_overlay(self.arm, ["DEF-upper_arm.L", "DEF-breast.L"])
        names = [n for n, _ in sticks]
        self.assertEqual(names, ["DEF-upper_arm.L"], "跨半身的废骨不能画，否则整张图是一团交叉线")


if __name__ == "__main__":
    # blender -b --python 下 sys.argv 是完整 blender argv，unittest.main() 会拿它走 argparse
    # → "unrecognized arguments" + rc=2，一个测试都不跑（实测）。
    unittest.main(argv=[_sys.argv[0]])
