# -*- coding: utf-8 -*-
"""core.weight.leg_face_weight：腿面权重和的唯一实现。

这段口径此前在 5 个 skirt 脚本里逐字复制（同一行推导式），改一处漏一处就会让
同一条裙算出两种穿模率。本测试不依赖 bpy——用最小假对象，能直接跑 python3 -m unittest。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.weight import LEG_FACE_BONES, LEG_FACE_W, leg_face_weight  # noqa: E402


class _G:
    """weight 尺度的极小替身：只要 .group 与 .weight。"""

    __slots__ = ("group", "weight")

    def __init__(self, group, weight):
        self.group = group
        self.weight = weight


class _V:
    __slots__ = ("groups",)

    def __init__(self, *groups):
        self.groups = list(groups)


class _Me:
    def __init__(self, *verts):
        self.vertices = list(verts)


# 顶点组表：0=DEF-thigh.L 1=DEF-shin.L 2=DEF-thigh.001 3=spine 4=AutoSkirt
GN = {0: "DEF-thigh.L", 1: "DEF-shin.L", 2: "DEF-thigh.001", 3: "spine", 4: "AutoSkirt"}


class LegFaceWeight(unittest.TestCase):
    def test_pure_thigh(self):
        me = _Me(_V(_G(0, 0.8)))
        self.assertEqual(leg_face_weight(me, GN), [0.8])

    def test_thigh_plus_shin(self):
        me = _Me(_V(_G(0, 0.4), _G(1, 0.35)))
        self.assertAlmostEqual(leg_face_weight(me, GN)[0], 0.75)

    def test_suffix_variant_counts(self):
        # DEF-thigh.001 也算腿骨：startswith 前缀匹配，不要求精确组名
        me = _Me(_V(_G(2, 0.6)))
        self.assertAlmostEqual(leg_face_weight(me, GN)[0], 0.6)

    def test_non_leg_bones_ignored(self):
        me = _Me(_V(_G(3, 0.9), _G(4, 0.5)))
        self.assertEqual(leg_face_weight(me, GN), [0.0])

    def test_empty_mesh(self):
        self.assertEqual(leg_face_weight(_Me(), GN), [])

    def test_empty_groups(self):
        self.assertEqual(leg_face_weight(_Me(_V()), GN), [0.0])

    def test_per_vertex_order_kept(self):
        me = _Me(_V(_G(0, 1.0)), _V(_G(3, 1.0)), _V(_G(1, 0.5)))
        self.assertEqual(leg_face_weight(me, GN), [1.0, 0.0, 0.5])

    def test_threshold_boundary(self):
        # 判定在调用方：0.349 不算腿皮、0.351 算；函数本身只给数
        lo = leg_face_weight(_Me(_V(_G(0, 0.349))), GN)[0]
        hi = leg_face_weight(_Me(_V(_G(0, 0.351))), GN)[0]
        self.assertFalse(lo > LEG_FACE_W)
        self.assertTrue(hi > LEG_FACE_W)

    def test_bones_constant_shape(self):
        self.assertEqual(LEG_FACE_BONES, ("DEF-thigh", "DEF-shin"))
        self.assertEqual(LEG_FACE_W, 0.35)


if __name__ == "__main__":
    unittest.main(verbosity=2)
