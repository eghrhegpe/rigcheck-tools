# -*- coding: utf-8 -*-
"""真实 Blender 步态行为基线：程序化夹具上跑 walk/run，钉住几何不变量与输出契约。

不锁全量浮点快照：只断言脚底接地、双支撑离地、滑步抖动、膝盖前向、骨盆轨迹、
网格边长比与导出 GLB 的动作/关键帧摘要，避免不同 Blender 版本产生无意义回归。

用法：python3 -m unittest tests.test_anim_gait_blender -v（找不到 blender 时 SkipTest）
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402

MAKE = ROOT / "fixtures" / "make_gait_fixture.py"


def _glb_json(path):
    b = Path(path).read_bytes()
    n = struct.unpack_from("<I", b, 12)[0]
    return json.loads(b[20:20 + n])


class TestAnimGaitBlenderBaseline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def _run(self, script, *args, timeout=240):
        return subprocess.run(
            [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
             "-P", str(script), "--", *map(str, args)],
            capture_output=True, text=True, timeout=timeout,
            env=dict(os.environ, PYTHONPATH=os.pathsep.join(
                [str(ROOT), "/home/user/dev/_tools/pylib", os.environ.get("PYTHONPATH", "")])))

    def test_walk_run_baseline_and_contract(self):
        with tempfile.TemporaryDirectory() as td:
            glb = os.path.join(td, "gait.glb")
            gen = self._run(MAKE, "--out", glb)
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("GAIT_FIXTURE", gen.stdout)
            for mode, action, lift, stride, stance in (
                    ("walk", "walk_ik", 0.05, 0.22, 0.6),
                    ("run", "run_ik", 0.11, 0.26, 0.4)):
                out_glb = os.path.join(td, mode + ".glb")
                outdir = os.path.join(td, mode + "_out")
                r = self._run(ROOT / "anim" / ("anim_ik_%s.py" % mode), glb, out_glb,
                              "--out", outdir, "--edge-metric")
                log = (r.stdout or "") + "\n" + (r.stderr or "")
                self.assertEqual(r.returncode, 0, log[-3000:])
                self.assertIn("VERDICT PASS", log)
                rep_path = Path(outdir) / ("%s_ik.json" % mode)
                self.assertTrue(rep_path.is_file(), str(rep_path))
                d = json.loads(rep_path.read_text(encoding="utf-8"))
                self.assertEqual(d["frames"], 24)
                self.assertAlmostEqual(d["stride"], stride, places=6)
                self.assertAlmostEqual(d["lift"], lift, places=6)
                self.assertAlmostEqual(d["stance"], stance, places=6)
                self.assertEqual(len(d["log"]), 25)
                self.assertEqual([row[0] for row in d["log"]], list(range(25)))
                # 脚底接地/双支撑/滑步容差（几何不变量，不是全量浮点）
                self.assertLessEqual(d["sole_max_mm"], 2.0)
                self.assertLessEqual(d["sole_dual_max_mm"], 12.0)
                self.assertLessEqual(d["slide_max_mm"], 2.0)
                self.assertIsNotNone(d["knee_forward_min_mm"])
                self.assertGreaterEqual(d["knee_forward_min_mm"], -5.0)
                self.assertIsNotNone(d["pelvis_z_range_mm"])
                self.assertGreater(d["pelvis_z_range_mm"], 0.0)
                self.assertLess(d["pelvis_z_range_mm"], 80.0)
                self.assertIsNotNone(d["max_edge_ratio"])
                self.assertGreaterEqual(d["max_edge_ratio"], 1.0)
                self.assertLess(d["max_edge_ratio"], 1.5)
                self.assertEqual(d["scope"]["meshes"], 1)
                self.assertTrue(d["parts"]["body"]["has_foot"])
                # 导出 GLB：动作名、槽/通道数与关键帧摘要
                g = _glb_json(out_glb)
                anims = {a.get("name"): a for a in g.get("animations", [])}
                self.assertIn(action, anims)
                self.assertIn("idle", anims)
                act = anims[action]
                self.assertGreater(len(act.get("channels", [])), 0)
                key_counts = {g["accessors"][s["input"]]["count"] for s in act.get("samplers", [])}
                self.assertIn(25, key_counts)


if __name__ == "__main__":
    unittest.main()
