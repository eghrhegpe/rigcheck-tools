"""test_skirt_depth_frames_override.py — 真资产（miko）上的两个方向。

miko 件：_archive/work-2026-12-10/.work/tripo_h35_miko_2026-12-08/card1_chain_skirt.blend
  - 有 25 根 SKIRT- 骨、cloth_long（裙）、leg_L/leg_R（腿）、DEF-thigh.L/DEF-shin.L（腿骨）
  - 但对象名不是 tripo_part_7/4 → 默认跑必然 NO_MEASURE
  - 传真名（--objs/--legs/--legbones）→ 应放行并出 json

本测试固定两件事：
  a) 默认参数 → rc=2 + NO_MEASURE（不许输出 60 行 0.000）
  b) 传真名 → rc=0 + DEPJSON，且读数 4.473mm / 12 点（rest 姿势原网格）
"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
SCRIPT = HERE / "skirt" / "skirt_depth_frames.py"
MIKO = (
    ROOT
    / "_archive/work-2026-12-10/.work/tripo_h35_miko_2026-12-08/card1_chain_skirt.blend"
)
LEGB = "DEF-thigh.L,DEF-shin.L,DEF-thigh.R,DEF-shin.R"


class DepthFramesOverride(unittest.TestCase):
    def _run(self, extra):
        exe = try_find()
        if not exe:
            self.skipTest("blender not found")
        if not MIKO.exists():
            self.skipTest("miko asset missing: %s" % MIKO)
        return subprocess.run(
            [exe, "-b", str(MIKO), "--factory-startup", "-P", str(SCRIPT), "--", "t"] + extra,
            capture_output=True, text=True, timeout=420, cwd="/tmp",
        )

    def test_default_is_no_measure(self):
        r = self._run([])
        self.assertEqual(r.returncode, 2, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("NO_MEASURE", r.stdout)
        self.assertNotIn("DEP 1 ", r.stdout)

    def test_explicit_names_pass_and_measure(self):
        r = self._run(
            ["--objs", "cloth_long", "--legs", "leg_L,leg_R", "--legbones", LEGB]
        )
        self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("DEPJSON", r.stdout)
        self.assertIn("DEP 1 4.473 12", r.stdout)
        self.assertNotIn("NO_MEASURE", r.stdout)


if __name__ == "__main__":
    unittest.main()
