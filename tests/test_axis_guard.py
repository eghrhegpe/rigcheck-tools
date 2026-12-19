# AI生成
"""test_axis_guard.py — 「轴」的回归：正确朝向必须过，故意用错轴必须红

背景（2026-12-11）：审手袖污染时手写 `abs(co.x)` 当左右轴，这件 facing=+X → 得出「全身最宽 0.18、
没有手臂」。读数没错、轴错、结论反。本测试钉两件事：
  1. `axes_from_front` 的左右轴定义正确（纯函数，四向 + 斜向）；
  2. 真件上用「错轴」跑同一个断言必须失败 —— 判据会红，否则它只是装饰。

用法：python3 _rigcheck/test_axis_guard.py      （无 Blender 时只跑纯函数组）
"""
import json
import math
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = "/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/LIN_rigged_spring.blend"
SRC = os.path.join(HERE, "tools/gate/axis_guard.py")

sys.path.insert(0, HERE)
from tools.gate import axis_guard as ag  # noqa: E402


def _close(a, b, eps=1e-6):
    return all(abs(x - y) <= eps for x, y in zip(a, b))


class TestAxes(unittest.TestCase):
    def test_four_directions(self):
        cases = {(1, 0): (0, 1), (0, 1): (-1, 0), (-1, 0): (0, -1), (0, -1): (1, 0)}
        for front, lateral in cases.items():
            ax = ag.axes_from_front(front)
            self.assertTrue(_close(ax["lateral"][:2], lateral), "%r → %r" % (front, ax["lateral"]))

    def test_orthogonal_and_unit(self):
        ax = ag.axes_from_front((0.6, 0.8))
        f, s = ax["front"][:2], ax["lateral"][:2]
        self.assertAlmostEqual(f[0] * s[0] + f[1] * s[1], 0.0, places=6)   # 正交
        self.assertAlmostEqual(math.hypot(*s), 1.0, places=6)              # 单位长

    def test_zero_front_refused(self):
        with self.assertRaises(ValueError):
            ag.axes_from_front((0.0, 0.0))


class TestGuardOnSynthetic(unittest.TestCase):
    """合成的 T-pose 点云：左右 ±0.40（手臂），前后 ±0.10，肩高 0.75。"""

    def _cloud(self):
        pts = []
        for y in (-0.40, -0.30, 0.30, 0.40):
            for x in (-0.10, 0.0, 0.10):
                pts.append((x, y, 0.75))
        for i in range(60):                                   # 手臂区要有够多顶点
            pts.append((0.0, 0.40 * (-1) ** i, 0.74))
        return pts

    def test_right_axis_passes(self):
        ax = ag.axes_from_front((1, 0))                       # facing +X → 左右轴 Y
        r = ag.tpose_guard(self._cloud(), ax)
        self.assertTrue(r["ok"], r["reason"])
        self.assertAlmostEqual(r["extents"]["lateral"], 0.80, places=3)

    def test_wrong_axis_goes_red(self):
        ax = ag.axes_from_front((0, 1))                       # 把前后当左右（本轮真实错误）
        r = ag.tpose_guard(self._cloud(), ax)
        self.assertFalse(r["ok"], "错轴竟然通过了：%s" % r)
        self.assertIn("未超过", r["reason"])


@unittest.skipUnless(os.path.exists(REAL), "真 blend 不在本机")
class TestGuardOnRealRig(unittest.TestCase):
    def _run(self, ratio=1.3):
        out = subprocess.run([sys.executable, SRC, REAL, "--json", "--ratio=%s" % ratio],
                             capture_output=True, text=True,
                             env={**os.environ, "PYTHONPATH": HERE})
        return json.loads([l for l in out.stdout.splitlines() if l.startswith("{")][-1])

    def test_arms_visible(self):
        r = self._run()
        self.assertTrue(r["ok"], r.get("reason"))
        self.assertGreater(r["extents"]["lateral"], 0.7)       # 手臂展宽 ~0.80
        self.assertGreater(r["arm_region_verts"], 500)         # 手袖/手臂 1641 顶点
        self.assertGreater(r["arm_z"][0], 0.6)                 # 在肩高，不是裙摆

    def test_excludes_not_exported_sphere(self):
        # 场景里有 r=1.0 的 Icosphere（glTF_not_exported）；算进来横向会到 2.0
        r = self._run()
        self.assertLess(r["extents"]["lateral"], 1.0)

    def test_front_axis_not_taken_as_lateral(self):
        # 前后跨度 0.36 vs 左右 0.80：拿错轴时比值必须掉到 1.3 以下
        r = self._run()
        self.assertLess(r["extents"]["front"] * 1.3, r["extents"]["lateral"])


class CanonFrameTest(unittest.TestCase):
    """朝向归一到工作系：正面 → -Y（脚骨朝前），解剖左手 up×front → +X（.L 在左）。

    复现形状（2026-12-17 莲 Tripo 103 分件）：rig_stub 的 detect_frame 只换轴不翻符号，
    四个朝向里两个（面朝 +X / +Y）脚骨指向身后、.L 落在解剖右手侧 → 朝向敏感。
    """

    FACES = {"+X": (1.0, 0.0), "+Y": (0.0, 1.0), "-X": (-1.0, 0.0), "-Y": (0.0, -1.0)}

    def test_front_goes_to_minus_y(self):
        for label, f in self.FACES.items():
            deg = ag.canon_rot_deg(f)
            x, y = ag.rotate_xy(f[0], f[1], deg)
            self.assertAlmostEqual(x, 0.0, places=6, msg=label)
            self.assertAlmostEqual(y, -1.0, places=6, msg=label)
            self.assertEqual(ag.canon_rot_deg(label), deg, "字符串与向量两种写法必须同角")

    def test_anatomical_left_goes_to_plus_x(self):
        # up × front = (-fy, fx)；归一化后必须在 +X，biped 的 .L=+x 才是解剖左手
        for label, f in self.FACES.items():
            deg = ag.canon_rot_deg(f)
            x, y = ag.rotate_xy(-f[1], f[0], deg)
            self.assertAlmostEqual(x, 1.0, places=6, msg=label)
            self.assertAlmostEqual(y, 0.0, places=6, msg=label)

    def test_unknown_front_refused(self):
        self.assertIsNone(ag.canon_rot_deg("+Z"))
        self.assertIsNone(ag.canon_rot_deg(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
