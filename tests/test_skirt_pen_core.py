"""test_skirt_pen_core.py — 裙穿透几何核的等价性夹具（真 Blender，合成场景）。

覆盖 `skirt_pen_core` 的四条口径（闭合体深度 / 候选表 / 大腿插值 / lib 与 core 逐位一致），
细节见 `skirt_pen_core_fixture.py` 的 docstring。Blender 不在时 SKIP。
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

FIX = Path(__file__).resolve().parent / "skirt_pen_core_fixture.py"


class SkirtPenCore(unittest.TestCase):
    def test_fixture(self):
        exe = try_find()
        if not exe:
            self.skipTest("blender not found")
        r = subprocess.run(
            [exe, "-b", "--factory-startup", "-P", str(FIX)],
            capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-1000:])
        self.assertIn("RESULT PASS", r.stdout)


if __name__ == "__main__":
    unittest.main()
