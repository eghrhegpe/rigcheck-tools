"""test_skirt_pose_frames.py — 姿态驱动的逐帧穿深曲线在真资产上能跑。

miko 件 card1_chain_skirt.blend（52 骨 / 25 根 SKIRT / cloth_long / leg_L,R），
无 action，靠脚本摆左大腿 0→45°→0 共 60 帧。实测曲线峰值 23.52mm @ f=26。

同时固定：默认参数（tripo_part_7/4）必须 NO_MEASURE + rc=2。
"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
SCRIPT = HERE / "skirt" / "skirt_pose_frames.py"
MIKO = (
    ROOT
    / "_archive/work-2026-12-10/.work/tripo_h35_miko_2026-12-08/card1_chain_skirt.blend"
)
LEGB = "DEF-thigh.L,DEF-shin.L,DEF-thigh.R,DEF-shin.R"


class SkirtPoseFrames(unittest.TestCase):
    def _run(self, extra):
        exe = try_find()
        if not exe:
            self.skipTest("blender not found")
        if not MIKO.exists():
            self.skipTest("miko asset missing: %s" % MIKO)
        return subprocess.run(
            [exe, "-b", str(MIKO), "--factory-startup", "-P", str(SCRIPT), "--", "t"] + extra,
            capture_output=True, text=True, timeout=480, cwd="/tmp",
        )

    def test_default_is_no_measure(self):
        r = self._run([])
        self.assertEqual(r.returncode, 2, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("NO_MEASURE", r.stdout)

    def test_pose_curve_peak(self):
        r = self._run(
            ["--objs", "cloth_long", "--legs", "leg_L,leg_R", "--legbones", LEGB,
             "--bone", "DEF-thigh.L", "--angle", "45"]
        )
        self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-1200:])
        self.assertIn("DEPJSON", r.stdout)
        self.assertIn("PEAK max=23.52mm f=26", r.stdout)


if __name__ == "__main__":
    unittest.main()
