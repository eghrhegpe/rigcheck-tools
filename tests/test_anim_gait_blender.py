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
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def _run(self, script, *args, timeout=240):
        parts = [str(ROOT)]
        if os.environ.get("PYTHONPATH"):
            parts.append(os.environ["PYTHONPATH"])
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(parts))
        return subprocess.run(
            [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
             "-P", str(script), "--", *map(str, args)],
            capture_output=True, text=True, timeout=timeout, env=env)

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
                self.assertEqual(d["verdict"], "PASS")
                self.assertEqual(d["fail_reasons"], [])
                # 导出 GLB：动作名、槽/通道数与关键帧摘要
                g = _glb_json(out_glb)
                anims = {a.get("name"): a for a in g.get("animations", [])}
                self.assertIn(action, anims)
                self.assertIn("idle", anims)
                act = anims[action]
                self.assertGreater(len(act.get("channels", [])), 0)
                key_counts = {g["accessors"][s["input"]]["count"] for s in act.get("samplers", [])}
                self.assertIn(25, key_counts)


    def test_fault_injection_rejects_excess_stretch(self):
        """负控：把下腿列底环错绑到骨盆，真实 run 必须报 FAIL 且 rc!=0。"""
        with tempfile.TemporaryDirectory() as td:
            bad_glb = os.path.join(td, "bad_stretch.glb")
            gen = self._run(MAKE, "--out", bad_glb, "--fault", "stretch")
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            out_glb = os.path.join(td, "run.glb")
            outdir = os.path.join(td, "out")
            r = self._run(ROOT / "anim" / "anim_ik_run.py", bad_glb, out_glb,
                          "--out", outdir, "--edge-metric")
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertNotEqual(r.returncode, 0, log[-3000:])
            self.assertIn("L1=380.0 L2=400.0", log)
            self.assertIn("VERDICT FAIL", log)
            self.assertIn("GATE_FAIL", log)
            d = json.loads((Path(outdir) / "run_ik.json").read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "FAIL")
            self.assertGreater(d["max_edge_ratio"], 1.5)
            self.assertTrue(any("max_edge_ratio" in x for x in d["fail_reasons"]))
            self.assertLessEqual(d["sole_max_mm"], 2.0)


    def test_unequal_leg_lengths_use_geometric_knee_offset(self):
        """体型变体：大腿 220mm / 小腿 560mm，正常步态不得被膝前向读数误拒。"""
        with tempfile.TemporaryDirectory() as td:
            glb = os.path.join(td, "short_thigh.glb")
            gen = self._run(MAKE, "--out", glb, "--leg-profile", "short_thigh")
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("profile=short_thigh", gen.stdout)
            out_glb = os.path.join(td, "walk.glb")
            outdir = os.path.join(td, "out")
            r = self._run(ROOT / "anim" / "anim_ik_walk.py", glb, out_glb,
                          "--out", outdir, "--edge-metric")
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-3000:])
            self.assertIn("VERDICT PASS", log)
            self.assertNotIn("GATE_FAIL", log)
            d = json.loads((Path(outdir) / "walk_ik.json").read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "PASS")
            self.assertEqual(d["fail_reasons"], [])
            # 旧「膝-髋踝中点」投影会因大腿短而读出约 -24mm；几何不变量应接近 0。
            self.assertGreater(d["knee_forward_min_mm"], -5.0)
            self.assertLessEqual(d["sole_max_mm"], 2.0)
            self.assertLessEqual(d["slide_max_mm"], 2.0)


    def test_neg_x_facing_resolves_forward_and_passes(self):
        """朝向变体：整角色面向 -X，前向解析与膝/脚侧别不得写死 +X。"""
        with tempfile.TemporaryDirectory() as td:
            glb = os.path.join(td, "neg_x.glb")
            gen = self._run(MAKE, "--out", glb, "--facing", "neg_x")
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("facing=neg_x", gen.stdout)
            out_glb = os.path.join(td, "walk.glb")
            outdir = os.path.join(td, "out")
            r = self._run(ROOT / "anim" / "anim_ik_walk.py", glb, out_glb,
                          "--out", outdir, "--edge-metric")
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-3000:])
            self.assertIn("FORWARD (-1.000", log)
            self.assertIn("conflicts=[]", log)
            self.assertIn("VERDICT PASS", log)
            d = json.loads((Path(outdir) / "walk_ik.json").read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "PASS")
            self.assertEqual(d["fail_reasons"], [])
            self.assertGreater(d["knee_forward_min_mm"], -5.0)
            self.assertLessEqual(d["sole_max_mm"], 2.0)
            self.assertLessEqual(d["sole_dual_max_mm"], 12.0)
            self.assertLessEqual(d["slide_max_mm"], 2.0)


    def test_fault_injection_rejects_slide(self):
        """负控：脚骨偏离踝关节 80mm，真实 walk 必须报滑步超线并拒判。"""
        with tempfile.TemporaryDirectory() as td:
            bad_glb = os.path.join(td, "bad_slide.glb")
            gen = self._run(MAKE, "--out", bad_glb, "--fault", "slide")
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            out_glb = os.path.join(td, "walk.glb")
            outdir = os.path.join(td, "out")
            r = self._run(ROOT / "anim" / "anim_ik_walk.py", bad_glb, out_glb,
                          "--out", outdir)
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertNotEqual(r.returncode, 0, log[-3000:])
            self.assertIn("VERDICT FAIL", log)
            self.assertIn("GATE_FAIL", log)
            d = json.loads((Path(outdir) / "walk_ik.json").read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "FAIL")
            self.assertGreater(d["slide_max_mm"], 2.0)
            self.assertTrue(any("slide_mm" in x for x in d["fail_reasons"]), d["fail_reasons"])
            self.assertLessEqual(d["sole_max_mm"], 2.0)


    def test_fault_injection_rejects_reverse_knee_independently(self):
        """负控：小腿骨 head 后偏 50mm（骨长/权重不变），仅反关节项拒判。"""
        with tempfile.TemporaryDirectory() as td:
            bad_glb = os.path.join(td, "bad_knee.glb")
            gen = self._run(MAKE, "--out", bad_glb, "--fault", "reverse_knee")
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
            self.assertIn("fault=reverse_knee", gen.stdout)
            out_glb = os.path.join(td, "walk.glb")
            outdir = os.path.join(td, "out")
            r = self._run(ROOT / "anim" / "anim_ik_walk.py", bad_glb, out_glb,
                          "--out", outdir, "--edge-metric")
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertNotEqual(r.returncode, 0, log[-3000:])
            self.assertIn("VERDICT FAIL", log)
            self.assertIn("GATE_FAIL", log)
            d = json.loads((Path(outdir) / "walk_ik.json").read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "FAIL")
            self.assertEqual(len(d["fail_reasons"]), 1, d["fail_reasons"])
            self.assertIn("knee_forward_min_mm", d["fail_reasons"][0])
            self.assertLess(d["knee_forward_min_mm"], -5.0)
            # 其余指标不得连带超线：证明拒判来自反关节本身，而非脚底/滑步/拉伸。
            self.assertLessEqual(d["sole_max_mm"], 2.0)
            self.assertLessEqual(d["sole_dual_max_mm"], 12.0)
            self.assertLessEqual(d["slide_max_mm"], 2.0)
            self.assertLessEqual(d["max_edge_ratio"], 1.5)


    def test_reverse_knee_threshold_boundary_4mm_pass_6mm_fail(self):
        """阈值边界：反关节后偏 4mm(<5mm 线) 正常通过，6mm(>5mm) 仅膝项拒判。"""
        with tempfile.TemporaryDirectory() as td:
            for mm, expect_pass in ((4, True), (6, False)):
                glb = os.path.join(td, "rev%d.glb" % mm)
                gen = self._run(MAKE, "--out", glb, "--fault", "reverse_knee",
                                "--reverse-knee-mm", str(mm))
                self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-2000:])
                out_glb = os.path.join(td, "walk%d.glb" % mm)
                outdir = os.path.join(td, "out%d" % mm)
                r = self._run(ROOT / "anim" / "anim_ik_walk.py", glb, out_glb,
                              "--out", outdir, "--edge-metric")
                log = (r.stdout or "") + "\n" + (r.stderr or "")
                d = json.loads((Path(outdir) / "walk_ik.json").read_text(encoding="utf-8"))
                self.assertAlmostEqual(d["knee_forward_min_mm"], -float(mm), places=1)
                self.assertLessEqual(d["sole_max_mm"], 2.0)
                self.assertLessEqual(d["sole_dual_max_mm"], 12.0)
                self.assertLessEqual(d["slide_max_mm"], 2.0)
                self.assertLessEqual(d["max_edge_ratio"], 1.5)
                if expect_pass:
                    self.assertEqual(r.returncode, 0, log[-3000:])
                    self.assertIn("VERDICT PASS", log)
                    self.assertEqual(d["verdict"], "PASS")
                    self.assertEqual(d["fail_reasons"], [])
                else:
                    self.assertNotEqual(r.returncode, 0, log[-3000:])
                    self.assertIn("VERDICT FAIL", log)
                    self.assertIn("GATE_FAIL", log)
                    self.assertEqual(d["verdict"], "FAIL")
                    self.assertEqual(len(d["fail_reasons"]), 1, d["fail_reasons"])
                    self.assertIn("knee_forward_min_mm", d["fail_reasons"][0])


if __name__ == "__main__":
    unittest.main()
