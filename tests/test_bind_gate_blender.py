# -*- coding: utf-8 -*-
"""bind_gate 真实 Blender 夹具回归：骨架 + 多件权重网格 + walk Action。

验证空场景覆盖不到的业务阶段：G6r 严格读数/策略判词与配件豁免、G6/G6t 形变读数、
G8 真实 Action 归属，以及各阶段到 JSON 报告的状态传递。

用法：python3 -m unittest tests.test_bind_gate_blender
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

MAKE = ROOT / "fixtures" / "make_bind_gate_fixture.py"
GATE = ROOT / "bind" / "bind_gate.py"


class TestBindGateBlenderFixture(unittest.TestCase):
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

    def test_fixture_gates_and_report_contract(self):
        with tempfile.TemporaryDirectory() as td:
            blend = os.path.join(td, "gate_fixture.blend")
            report = os.path.join(td, "gate.json")
            gen = self._run("-P", MAKE, "--", "--out", blend)
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("action=walk_fixture", gen.stdout)
            self.assertIn("slots=['OBGateRig']", gen.stdout)

            r = self._run(blend, "-P", GATE, "--",
                          "--finger-mode", "off", "--probe-empty", "DEF-spine.006",
                          "--json", report, "--quiet")
            out = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, out[-3000:])
            self.assertIn("GATE G8 clip_motion OK｜clips walk_fixture", out)
            self.assertIn("GATE G6r accessories｜配件尺度刚性 1 件 / 26 v", out)
            self.assertIn("GATE G6r raw(strict) FAIL", out)
            self.assertIn("GATE verdict OK（G6r WARN）", out)
            self.assertTrue(os.path.isfile(report))

            with open(report, encoding="utf-8") as f:
                doc = json.load(f)
            self.assertEqual(doc["verdict"], "OK")
            self.assertEqual(doc["fail"], [])
            self.assertEqual(doc["warns"], ["G6r"])
            self.assertEqual(doc["scope"]["verdict"], "OK")
            self.assertEqual(doc["scope"]["meshes"], 6)
            self.assertEqual(doc["scope"]["verts"], 156)
            self.assertEqual(doc["g3"]["verdict"], "OK")
            self.assertEqual(doc["g6"]["verdict"], "OK")
            self.assertEqual(doc["g6t"]["verdict"], "OK")
            self.assertEqual(doc["g6t"]["torso_probe"]["status"], "measured")
            self.assertEqual(doc["g6t"]["torso_probe"]["bones"], ["DEF-spine"])
            self.assertEqual(doc["g6t"]["torso_probe"]["rows"], 6)
            self.assertEqual(doc["g6r"]["verdict"], "WARN")
            self.assertEqual(doc["g6r"]["raw_verdict"], "FAIL")
            self.assertEqual(doc["g6r"]["raw_share"], 16.67)
            self.assertEqual(doc["g6r"]["accessories"], [{"part": "charm", "verts": 26}])
            self.assertEqual(doc["g6r"]["accessory_verdict"], "WARN")
            self.assertEqual(doc["g8"]["verdict"], "OK")
            self.assertEqual(doc["g8"]["clips"], ["walk_fixture"])
            self.assertEqual(doc["g8"]["dead"], [])
            self.assertEqual(doc["g9"]["weighted"], 10)
            self.assertEqual(doc["g9"]["broken"], [])


if __name__ == "__main__":
    unittest.main()