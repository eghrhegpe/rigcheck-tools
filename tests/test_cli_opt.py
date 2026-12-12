"""test_cli_opt.py — `rigcheck_util.cliop`：15 个脚本的 arg() 原来调一个全仓不存在的 `_cliop`。"""
import sys, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import cliop


class Cliop(unittest.TestCase):
    def test_equals_double_dash(self):
        self.assertEqual(cliop(["--angles=0,30"], "angles", "d"), "0,30")

    def test_equals_bare(self):
        self.assertEqual(cliop(["piece=tripo_part_7"], "piece", "x"), "tripo_part_7")

    def test_space_form(self):
        self.assertEqual(cliop(["--piece", "tripo_part_8"], "piece", "x"), "tripo_part_8")

    def test_missing_returns_default_verbatim(self):
        self.assertEqual(cliop([], "n", 6), 6)

    def test_flag_without_value_keeps_default(self):
        self.assertEqual(cliop(["--fill", "--other", "1"], "fill", "auto"), "auto")


if __name__ == "__main__":
    unittest.main()
