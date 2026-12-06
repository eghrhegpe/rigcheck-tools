"""repose 的骨架拉直与角度对齐：合成两臂骨架，不碰真实资产。"""
import math
import unittest

import bpy
from mathutils import Vector

import repose  # 收集阶段绑定：别的测试会清 sys.modules，运行期再 import 会丢 mathutils


def _arm():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ad = bpy.data.armatures.new("A")
    ob = bpy.data.objects.new("A", ad)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = ad.edit_bones
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        up = ebs.new(f"DEF-upper_arm.{side}")
        up.head = (sgn * 0.02, 0, 1.0)
        up.tail = (sgn * 0.05, 0, 1.0)
        fa = ebs.new(f"DEF-forearm.{side}")
        fa.head = up.tail
        fa.tail = (sgn * 0.19, 0, 0.92)          # 肘弯 ~40°
        fa.parent = up
        hd = ebs.new(f"DEF-hand.{side}")
        hd.head = fa.tail
        hd.tail = (sgn * 0.25, 0, 0.83)          # 腕再折一笔
        hd.parent = fa
    bpy.ops.object.mode_set(mode="OBJECT")
    return ob


class StraightenTest(unittest.TestCase):
    def setUp(self):
        self.arm = _arm()

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def _angles(self, side):
        sgn = 1.0 if side == "L" else -1.0
        b = self.arm.data.bones
        up, fa, hd = (b[f"DEF-{n}.{side}"] for n in ("upper_arm", "forearm", "hand"))
        d1 = (up.tail_local - up.head_local).normalized()
        d2 = (fa.tail_local - fa.head_local).normalized()
        d3 = (hd.tail_local - hd.head_local).normalized()
        return (math.degrees(d1.angle(Vector((sgn, 0, 0)))),
                math.degrees(d1.angle(d2)), math.degrees(d2.angle(d3)))

    def test_mirrored_side_does_not_double_angle(self):
        """镜像侧叉积反号：不加方向自检会把肘弯角翻倍。"""
        bpy.context.view_layer.objects.active = self.arm
        bpy.ops.object.mode_set(mode="EDIT")
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            repose.straighten(self.arm.data.edit_bones, side, sgn)
        bpy.ops.object.mode_set(mode="OBJECT")
        for side in ("L", "R"):
            pitch, elbow, wrist = self._angles(side)
            self.assertLess(pitch, 0.5, f"{side} 上臂没抬平 {pitch:.1f}")
            self.assertLess(elbow, 0.5, f"{side} 肘没直 {elbow:.1f}")
            self.assertLess(wrist, 0.5, f"{side} 腕没直 {wrist:.1f}")

    def test_no_straighten_keeps_bent(self):
        for side in ("L", "R"):
            _, elbow, _ = self._angles(side)
            self.assertGreater(elbow, 20.0, f"{side} 初始就该是弯的")


if __name__ == "__main__":
    unittest.main()
