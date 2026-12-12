"""姿态判词：纯函数层。实测 14 个交付件 0 个落 T/A，所以阈值只拦"明显不是"。"""
import unittest

from pose.pose_audit import classify


class Classify(unittest.TestCase):
    def test_t_pose(self):
        self.assertEqual(classify(0, 0, 0), "T")
        self.assertEqual(classify(-8, 10, 11), "T")

    def test_a_pose(self):
        self.assertEqual(classify(-45, 0, 0), "A")
        self.assertEqual(classify(-52, 12, 0), "A")

    def test_between_is_noncanon(self):
        self.assertEqual(classify(-20, 0, 0), "NONCANON")   # 20° 既不是 T 也不是 A
        self.assertEqual(classify(-54.4, 34.6, 60.0), "NONCANON")  # 芳乃实测
        self.assertEqual(classify(-72.5, 63.1, 0), "NONCANON")     # 丛雨实测

    def test_straight_but_steep_is_noncanon(self):
        self.assertEqual(classify(-72, 5, 0), "NONCANON")

    def test_wrist_does_not_decide(self):
        # 手骨天然带弯，腕角只报告；莲 pitch=-0.6/elbow=1.7/wrist=59.3 曾被误杀
        self.assertEqual(classify(0, 0, 40), "T")
        self.assertEqual(classify(-0.6, 1.7, 59.3), "T")

    def test_none_wrist_tolerated(self):
        self.assertEqual(classify(-45, 0, None), "A")


if __name__ == "__main__":
    unittest.main()
