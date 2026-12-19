"""test_skirt_guard_blender.py — 用真 Blender 跑正例/反证夹具，验 skirt_guard 不误伤。

夹具是合成场景（不是鞍马小春那件真资产）：真资产正例只能在资产机上验。
本测试只回答两件事：
  1) 三前提齐全时要放行（不能一律 NO_MEASURE）；
  2) 抽掉裙骨链时要拦下（守卫不能形同虚设）。
Blender 不在时 SKIP（用 blender_path.try_find 判定，同其他依赖 blender 的测试）。
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

FIX = Path(__file__).resolve().parent / "skirt_guard_positive.py"


class SkirtGuardBlender(unittest.TestCase):
    def _run(self, broken=False):
        exe = try_find()
        if not exe:
            self.skipTest("blender not found")
        env = dict(os.environ)
        if broken:
            env["SKIRT_FIX_BROKEN"] = "1"
        return subprocess.run(
            [exe, "-b", "--factory-startup", "-P", str(FIX)],
            capture_output=True, text=True, env=env, timeout=300,
        )

    def test_measurable_scene_passes(self):
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertIn("PASS_POSITIVE", r.stdout)

    def test_rejects_when_skirt_chain_removed(self):
        r = self._run(broken=True)
        self.assertEqual(r.returncode, 1, r.stdout[-1500:] + r.stderr[-1500:])
        self.assertIn("FAIL_POSITIVE", r.stdout)
        self.assertIn("no_skirt_chain", r.stdout)


if __name__ == "__main__":
    unittest.main()
