# -*- coding: utf-8 -*-
"""test_smoke_start.py — 启动冒烟不得执行带 __main__ 守卫的脚本主体（会写盘/挂住）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.ci import smoke_start as S  # noqa: E402


class RunPyNoSideEffect(unittest.TestCase):
    def test_guarded_main_is_not_executed(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / "side_effect.txt"
            script = Path(td) / "tool.py"
            script.write_text(
                "from pathlib import Path\n"
                "def main():\n"
                f"    Path({str(marker)!r}).write_text('dirty', encoding='utf-8')\n"
                "if __name__ == '__main__':\n"
                "    main()\n", encoding="utf-8")
            rc, out, err = S.run_py(script, 10)
            self.assertEqual(rc, 0, err[-300:])
            self.assertFalse(marker.exists(), "冒烟执行了 main，产生写盘副作用")

    @unittest.skipUnless(S.BLENDER, "blender 不在本机")
    def test_blender_import_skips_main(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / "blender_side_effect.txt"
            script = Path(td) / "tool_bl.py"
            script.write_text(
                "import bpy\n"
                "from pathlib import Path\n"
                "def main():\n"
                f"    Path({str(marker)!r}).write_text('dirty', encoding='utf-8')\n"
                "if __name__ == '__main__':\n"
                "    main()\n", encoding="utf-8")
            rc, out, err = S.run_blender_import(script, 60)
            self.assertEqual(rc, 0, err[-300:])
            self.assertFalse(marker.exists(), "Blender 冒烟执行了 main，产生写盘副作用")

    def test_syntax_error_in_top_level_still_caught(self):
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "bad.py"
            script.write_text(
                "def broken(:\n"
                "    pass\n"
                "if __name__ == '__main__':\n"
                "    pass\n", encoding="utf-8")
            rc, out, err = S.run_py(script, 10)
            self.assertNotEqual(rc, 0)
            self.assertEqual(S.classify(rc, out, err), "IMPORT_FAIL")


if __name__ == "__main__":
    unittest.main()
