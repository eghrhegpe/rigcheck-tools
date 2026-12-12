# -*- coding: utf-8 -*-
"""test_shot_turnaround.py — 视图取景与 q34 方向的纯函数契约

对齐行为：正交框 = max(相机横轴投影宽, 竖轴投影高) × 1.15。
q34 是 front/right 的 45° 平分向：投影宽约为 (w+d)/√2，高不变；
角色体型（高 > 宽）下 q34 与四视图取同一档视野，才谈得上「同尺度可比」。
"""
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from shot import shot_framing as T    # noqa: E402


class OrthoFrame(unittest.TestCase):
    def test_front_uses_height_for_tall_subject(self):
        # 宽 1.0 / 深 0.4 / 高 1.8 的立姿角色：正面取景由高决定
        spans = np.array([1.0, 0.4, 1.8])
        self.assertAlmostEqual(T.ortho_frame((0, -1, 0), spans), 1.8 * 1.15, places=6)

    def test_side_uses_height_too(self):
        spans = np.array([1.0, 0.4, 1.8])
        self.assertAlmostEqual(T.ortho_frame((1, 0, 0), spans), 1.8 * 1.15, places=6)

    def test_wide_subject_uses_width(self):
        # T-pose 扶手：横宽 3.0 压过高 1.8 → 正面必须放横向
        spans = np.array([3.0, 0.4, 1.8])
        self.assertAlmostEqual(T.ortho_frame((0, -1, 0), spans), 3.0 * 1.15, places=6)

    def test_q34_is_finite_and_not_narrower_than_height(self):
        spans = np.array([1.0, 0.4, 1.8])
        d = np.array([1.0, -1.0, 0.0]) / np.sqrt(2)
        got = T.ortho_frame(d, spans)
        self.assertTrue(np.isfinite(got))
        # 角色高 1.8 是竖向唯一大头：q34 若按「横投影宽 0.99」取景会把头顶裁掉
        self.assertAlmostEqual(got, 1.8 * 1.15, places=6)

    def test_q34_wide_subject_expands(self):
        # 宽帽 + 深裙（1.6/1.4）时斜投影宽 (1.6+1.4)/√2 ≈ 2.12 已超高 1.8 → 取宽
        spans = np.array([1.6, 1.4, 1.8])
        d = np.array([1.0, -1.0, 0.0]) / np.sqrt(2)
        self.assertAlmostEqual(T.ortho_frame(d, spans), (1.6 + 1.4) / np.sqrt(2) * 1.15, places=6)

    def test_q34_direction_from_front_and_side(self):
        d = T.q34_dir((0, -1, 0), (1, 0, 0))
        self.assertAlmostEqual(d[0], 1 / np.sqrt(2), places=6)
        self.assertAlmostEqual(d[1], -1 / np.sqrt(2), places=6)
        self.assertAlmostEqual(d[2], 0.0, places=6)
        self.assertAlmostEqual(float(np.linalg.norm(d)), 1.0, places=6)


class MaxDisp(unittest.TestCase):
    def test_identical_snapshots_are_zero(self):
        snap = {"a": [(0.0, 0.0, 0.0), (0.1, 0.0, 0.0)]}
        self.assertEqual(T.max_disp_mm(snap, snap), 0.0)

    def test_one_vertex_moved_three_cm_is_30mm(self):
        rest = {"a": [(0.0, 0.0, 0.0)]}
        now = {"a": [(0.03, 0.0, 0.0)]}
        self.assertAlmostEqual(T.max_disp_mm(rest, now), 30.0, places=6)

    def test_missing_object_or_vertex_is_skipped_not_faked(self):
        rest = {"a": [(0.0, 0.0, 0.0), (0.05, 0.0, 0.0)]}
        now = {"b": [(0.0, 0.0, 0.0)]}          # 名字不一致 + 顶点数不足
        self.assertEqual(T.max_disp_mm(rest, now), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
