"""真实仓族目录验收；独立于负控夹具，由全量回归和 CI 显式执行。"""
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


class LiveFamilyHealth(unittest.TestCase):
    def test_live_tree_has_no_docstring_degradation(self):
        """真树必须非空、无重复/抢占引导；不能拿未运行的 F821 当通过。"""
        self.assertIsNotNone(find_spec("flake8"), "全树验收需要 requirements-ci.txt 的 Flake8")
        res = toollint.check_family_health(HERE)
        self.assertGreater(res["checked"], 300, "族目录覆盖异常，不能算全树验收")
        self.assertFalse(res["error"], res)
        self.assertFalse(res["skipped"], res)
        self.assertEqual(res["boot_before_doc"], [], res)
        self.assertEqual(res["dup_boot"], [], res)
        self.assertEqual(res["f821"], [], res)


if __name__ == "__main__":
    unittest.main()
