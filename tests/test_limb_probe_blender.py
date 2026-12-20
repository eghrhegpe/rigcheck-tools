# -*- coding: utf-8 -*-
"""limb_probe 真实 Blender 冒烟：用 fixtures/foot_rigid.blend 跑通入口、JSON 契约与三联图落盘。

用法：
    python3 -m unittest tests.test_limb_probe_blender
    # 或直接：
    blender -b fixtures/foot_rigid.blend -P diagnostics/probes/limb_probe.py -- \
        --bone DEF-foot.L --deg 25 --outdir /tmp/x --tag foot --res 128 --pair 0

找不到本机 Blender 时整类跳过（不算通过）。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402

FIXTURE = ROOT / "fixtures" / "foot_rigid.blend"
SCRIPT = ROOT / "diagnostics" / "probes" / "limb_probe.py"


class TestLimbProbeBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")
        if not FIXTURE.exists():
            raise unittest.SkipTest("跳过（不算通过）：缺 fixtures/foot_rigid.blend 夹具")

    def test_foot_rigid_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            cmd = [
                self.exe, "-b", str(FIXTURE), "-P", str(SCRIPT), "--",
                "--bone", "DEF-foot.L", "--deg", "25", "--outdir", td,
                "--tag", "foot", "--res", "128", "--pair", "0",
            ]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            out = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, out[-2000:])
            self.assertNotIn("Traceback (most recent call last)", out)
            self.assertIn("LIMB_OK", out)

            jp = os.path.join(td, "foot.json")
            self.assertTrue(os.path.isfile(jp), out[-2000:])
            with open(jp, encoding="utf-8") as f:
                data = json.load(f)
            # DEF-foot.L 被解析到控制骨 foot_ik.L；夹具是单足刚性骨，25° 后应判 LIMB_OK
            self.assertEqual(data["bone"], "foot_ik.L")
            self.assertEqual(data["mode"], "ctrl(foot_ik.L)")
            self.assertEqual(data["defect"], "LIMB_OK")
            self.assertEqual(data["region_verts"], 270)
            self.assertEqual(data["moved_verts"], 270)
            self.assertGreater(data["max_disp_mm"], 0.0)
            self.assertEqual(data["contaminated_bones"], {})

            for view in ("front", "side"):
                for kind in ("rest", "pose", "heat", "diff", "panel"):
                    p = os.path.join(td, "foot_%s_%s.png" % (kind, view))
                    self.assertTrue(os.path.isfile(p), p)
                    self.assertGreater(os.path.getsize(p), 0, p)


if __name__ == "__main__":
    unittest.main()