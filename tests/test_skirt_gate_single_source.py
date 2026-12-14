"""test_skirt_gate_single_source.py — 形变/穿透门的「单源」契约

钉两件事：
1. 数值口径：`rigcheck_util.gate_mm` = 身高 × 0.9%（mm），下限 1mm。
   1.0m → 9.0mm；0.263m → 2.37mm；0.05m → 1.0mm（floor）。
2. 代码口径：`skirt_strain_field` 的 GATE 不再写死 9.0，改读 `ru.gate_mm(HEIGHT)`；
   显式 `GATE=` 仍可覆盖（这是 CLI 参数，不是代码默认值）。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import rigcheck_util as ru  # noqa: E402


class GateMmSingleSource(unittest.TestCase):
    def test_numeric(self):
        self.assertAlmostEqual(ru.gate_mm(1.0), 9.0, places=6)
        self.assertAlmostEqual(ru.gate_mm(0.263), 2.367, places=3)
        self.assertEqual(ru.gate_mm(0.05), 1.0)    # 低于 floor 一律 1mm

    def test_strain_field_uses_single_source(self):
        s = (HERE / "skirt" / "skirt_strain_field.py").read_text(encoding="utf-8")
        self.assertIn("ru.gate_mm(HEIGHT)", s)
        self.assertIn('GATE_ARG', s)
        self.assertNotIn('float(arg("GATE", 9.0))', s, "GATE 仍写死 9.0")
        self.assertNotIn("HEIGHT * 9.0", s, "仍在本地乘 9.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
