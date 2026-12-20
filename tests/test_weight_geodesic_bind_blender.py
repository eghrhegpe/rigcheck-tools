# -*- coding: utf-8 -*-
"""weight_geodesic_bind 真实 Blender 冒烟：在 foot_rigid 夹具上跑 --dry-run，钉住报告契约与不改权重。

用法：
    python3 -m unittest tests.test_weight_geodesic_bind_blender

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
SCRIPT = ROOT / "tools" / "weight" / "weight_geodesic_bind.py"


class TestWeightGeodesicBindBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")
        if not FIXTURE.exists():
            raise unittest.SkipTest("跳过（不算通过）：缺 fixtures/foot_rigid.blend 夹具")

    def test_dry_run_report_on_foot_rigid(self):
        with tempfile.TemporaryDirectory() as td:
            rp = os.path.join(td, "report.json")
            cmd = [
                self.exe, "-b", str(FIXTURE), "-P", str(SCRIPT), "--",
                "--dry-run", "--report", rp,
            ]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            out = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, out[-2000:])
            self.assertNotIn("Traceback (most recent call last)", out)
            self.assertIn("islands=", out)
            self.assertIn("孤岛 n=", out)
            self.assertTrue(os.path.isfile(rp), out[-2000:])
            with open(rp, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["seed"], 0.05)
            self.assertEqual(len(data["meshes"]), 1)
            m = data["meshes"][0]
            self.assertEqual(m["mesh"], "foot_shell")
            self.assertEqual(m["verts"], 270)
            self.assertTrue(m["dry"])
            self.assertFalse(m["blend"])
            self.assertGreaterEqual(m["seeds"], 1)
            self.assertEqual(m["unreached"], 0)
            self.assertEqual(m["changed"], 0)  # 夹具只有一根变形骨，重分骨不应改判任何顶点


if __name__ == "__main__":
    unittest.main()