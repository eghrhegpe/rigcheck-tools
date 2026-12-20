# AI生成
"""单位契约的断言：比例换算、身高守卫、骨锚点优先于网格包围盒。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.gate.units_contract import Landmarks, check_height, frac_to_abs, abs_to_frac  # noqa: E402


class TestFracMath(unittest.TestCase):
    def test_roundtrip(self):
        for f in (0.0, 0.25, 0.667, 1.0):
            z = frac_to_abs(f, -0.001, 0.8167)
            self.assertAlmostEqual(abs_to_frac(z, -0.001, 0.8167), f, places=9)

    def test_zero_height_raises(self):
        with self.assertRaises(ValueError):
            abs_to_frac(0.5, 0.1, 0.1)

    def test_known_landmark(self):
        # 莲：腰口 0.545 在 Head-脚锚点（-0.001..0.8167）下应落在 0.667 附近
        L = Landmarks(-0.001, 0.8167)
        self.assertAlmostEqual(L.frac(0.545), 0.667, places=2)
        self.assertAlmostEqual(L.z(0.667), 0.544, places=2)


class TestHeightGuard(unittest.TestCase):
    def test_in_range(self):
        self.assertEqual(check_height(0.8177, expect=0.82)[1], "OK")

    def test_unit_soup(self):
        # 1 单位 GLB / 厘米制：必须判死，而不是静默算错
        self.assertEqual(check_height(1.0)[1], "OK")
        self.assertEqual(check_height(82.0)[1], "UNIT_OUT_OF_RANGE")
        self.assertEqual(check_height(0.01)[1], "UNIT_OUT_OF_RANGE")

    def test_drift(self):
        ok, code, _ = check_height(1.20, expect=0.82)
        self.assertFalse(ok)
        self.assertEqual(code, "HEIGHT_DRIFT")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class WaistConstant(unittest.TestCase):
    """腰口常量不许和字面量分叉：0.545m @ 0.8177m 身高 = 0.6665。"""

    def test_frac_matches_literal(self):
        # 必须以 sole 为原点换算，漏掉 -1.0mm 脚底偏移会差出 1mm 切面
        from tools.gate import units_contract as U
        self.assertLess(abs(U.SOLE_REF + U.WAIST_FRAC * U.HEIGHT_REF - 0.545), 5e-4)

    def test_repo_py_paths_include_family_scripts(self):
        from tools.gate import units_contract as U
        root = __import__("pathlib").Path(U._rc_ROOT)
        got = U.repo_py_paths()
        self.assertGreater(len(got), len(list(root.glob("*.py"))),
                           "sweep 仍只拿到根级脚本")

    def test_naive_frac_is_wrong(self):
        from tools.gate import units_contract as U
        self.assertGreater(abs(0.8177 * (0.545 / 0.8177) + U.SOLE_REF - 0.545), 5e-4)
