# -*- coding: utf-8 -*-
"""Blender 真实求值 NLA 语义回归（偏移/scale/reverse/repeat/同轨多 strip/恢复/子帧）。

用法：python3 tests/test_anim_blender_semantics.py
无 Blender 时自动跳过。
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.registry import blender_path  # noqa: E402

BLENDER = blender_path.find()


@unittest.skipUnless(os.path.exists(BLENDER), "本机没有 blender")
class TestBlenderNlaSemantics(unittest.TestCase):
    def test_real_blender_nla_pose_and_restore_semantics(self):
        script = HERE / "tests" / "blender_nla_semantics.py"
        r = subprocess.run([BLENDER, "-b", "--factory-startup", "--python-exit-code", "1",
                            "-P", str(script)], capture_output=True, text=True, timeout=180)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out[-2500:])
        self.assertIn("NLA_BLENDER_SEMANTICS_PASS", out)
        self.assertIn("offset_scale=True reverse=True repeat=True multi_strip=True restore=True subframe=True", out)
        self.assertIn("animated_strip_time=True", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
