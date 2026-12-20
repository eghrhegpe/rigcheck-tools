# -*- coding: utf-8 -*-
"""规则 26（import-order）负控：仓内 import 早于路径自举 / docstring 被挤后（2026-12-13）。

三种变体都在本仓真实发生且 testrun 全绿（testrun 只 import 文件、不跑 CLI）：
1. `import riglib` 在 `sys.path.insert` 之前 → Blender 起不来；
2. blender 脚本没有自举 → 同上；
3. import 插到模块 docstring 之前 → `__doc__` 变 None。
"""
import sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class ImportOrder(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "riglib.py").write_text("x = 1\n", encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def _w(self, name, src):
        (self.root / name).write_text(src, encoding="utf-8")

    def test_docstring_after_import_reports(self):
        self._w("d.py", 'import os\n"""module doc"""\n')
        hits = T.check_import_order(self.root)
        self.assertEqual([h[0] for h in hits], ["d.py"], hits)

    def test_repo_import_before_bootstrap_reports(self):
        self._w("b.py", "import bpy\nimport riglib\n\nsys.path.insert(0, '/x')\n")
        self.assertIn("b.py", [h[0] for h in T.check_import_order(self.root)])

    def test_blender_script_without_bootstrap_reports(self):
        self._w("c.py", "import bpy\nimport riglib\n")
        self.assertIn("c.py", [h[0] for h in T.check_import_order(self.root)])

    def test_ordered_bootstrap_is_clean(self):
        self._w("ok.py", "import sys\nsys.path.insert(0, '/x')\nimport bpy\nimport riglib\n")
        self.assertEqual(T.check_import_order(self.root), [])

    def test_aliased_sys_bootstrap_is_recognized(self):
        # 2026-12-19 实测 export_assert：`import sys as _rc_sys` + `_rc_sys.path.insert` 是有效自举。
        self._w("alias.py",
                "import sys as _rc_sys\n_rc_sys.path.insert(0, '/x')\nimport bpy\nimport riglib\n")
        self.assertEqual(T.check_import_order(self.root), [])

    def test_py_runner_without_bpy_is_out_of_scope(self):
        # python3 x.py 时 sys.path[0] 就是脚本目录，本来就能 import
        self._w("plain.py", "import sys\nimport riglib\nsys.path.insert(0, '/x')\n")
        self.assertEqual(T.check_import_order(self.root), [])


if __name__ == "__main__":
    unittest.main()
