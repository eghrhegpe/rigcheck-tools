# -*- coding: utf-8 -*-
"""bind_probe_deform：阶段助手单测（在 Blender 内自检）+ 真实 Blender 合成骨架冒烟。

纯 Python 可发现；找不到 Blender 时 SkipTest（native-blender lane 强制不得跳过）。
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

MAKE = ROOT / "fixtures" / "make_probe_deform_fixture.py"
PROBE = ROOT / "bind" / "bind_probe_deform.py"


class TestProbeDeformStages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def _run(self, *args, timeout=180):
        return subprocess.run([self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                               *map(str, args)], capture_output=True, text=True, timeout=timeout)

    def test_stage_helpers_inside_blender(self):
        r = self._run("-P", MAKE, "--", "--self-test")
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        self.assertEqual(r.returncode, 0, out[-2000:])
        self.assertIn("PROBE_DEFORM_SELFTEST_OK", out)

    def test_real_blender_smoke_single_bone(self):
        with tempfile.TemporaryDirectory() as td:
            blend = os.path.join(td, "probe_fixture.blend")
            gen = self._run("-P", MAKE, "--", "--out", blend)
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("PROBE_DEFORM_FIXTURE", gen.stdout)
            out = os.path.join(td, "probe.json")
            r = self._run(blend, "-P", PROBE, "--", "--out", out)
            self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-2000:])
            rep = json.loads(Path(out).read_text(encoding="utf-8"))
            self.assertEqual(rep["armature"], "Arm")
            self.assertGreater(rep["poses_run"], 0)
            self.assertIn(rep["deform_verdict"]["verdict"], ("PASS", "FAIL"))
            self.assertEqual(len(rep["all_poses"]), rep["poses_run"])
            self.assertTrue(all("gt_edge" in x for x in rep["all_poses"]))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
