# -*- coding: utf-8 -*-
"""NLA 混合模式 / influence（静态、斜坡、Animated Influence）真实 Blender 回归。

使用独立夹具 BlendArm（非 Rigify、全 XYZ、2 Action / 2 Track）：
- 帧 9 分别验证 REPLACE/ADD/SUBTRACT/MULTIPLY/COMBINE 与直接 Action 逐通道一致；
- verify 静态影响 0/0.25/0.5/1.0、blend_in/out=6 斜坡、非线性 Animated Influence；
- 锁定 use_animated_influence 与 blend_in/out 互斥的 Blender 5.2 求值语义；
- 验证 anim_action_eval 的 timing 元数据、ActionEvaluationContext 采样与恢复；
- 在 5 种 NLA 混合/影响状态运行 bind_audit，比较进入/退出快照、跨帧回刷、
  读数摘要一致与异常注入恢复。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_nla_blend_fixture.py"
PROBE = ROOT / "tests" / "nla_blend_probe.py"

ANIM_FRAMES = [1, 5, 9, 13, 17, 21, 25]
ANIM_WEIGHTS = [0.15, 0.5, 0.85, 0.575, 0.3, 0.5, 0.7]
ANIM_KEYS = [[1.0, 0.15, "LINEAR"], [9.0, 0.85, "LINEAR"],
             [17.0, 0.3, "LINEAR"], [25.0, 0.7, "LINEAR"]]


class TestNlaBlendBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_nla_blend_modes_influence_and_audit_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "nla_blend.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-3000:])
            self.assertIn("armatures=1 meshes=7 bones=18 actions=2 nla_tracks=2 "
                          "animated_influence=True", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=360, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("NLA_BLEND_PROBE OK", log)

            res = json.loads((Path(td) / "nla_blend_result.json").read_text(encoding="utf-8"))

            anim = res["default_anim"]
            self.assertEqual((anim["action"], anim["action_slot"], anim["use_nla"]),
                             (None, None, True))
            tracks = anim["tracks"]
            self.assertEqual([t["name"] for t in tracks], ["base_track", "mod_track"])
            self.assertTrue(all(t["mute"] is False for t in tracks))
            strips = {t["name"]: t["strips"][0] for t in tracks}
            base_s, mod_s = strips["base_track"], strips["mod_track"]
            self.assertEqual((base_s["action"], base_s["action_slot"]), ("blend_base", "OBBlendArm"))
            self.assertEqual((mod_s["action"], mod_s["action_slot"]), ("blend_mod", "OBBlendArm"))
            self.assertEqual((base_s["blend_type"], base_s["blend_in"], base_s["blend_out"],
                              base_s["use_auto_blend"], base_s["use_animated_influence"]),
                             ("REPLACE", 0.0, 0.0, False, False))
            self.assertEqual(base_s["fcurves"], [])
            self.assertEqual((mod_s["blend_type"], mod_s["blend_in"], mod_s["blend_out"],
                              mod_s["use_auto_blend"], mod_s["use_animated_influence"]),
                             ("ADD", 0.0, 0.0, False, True))
            self.assertAlmostEqual(mod_s["influence"], 0.85, places=4)
            self.assertEqual(len(mod_s["fcurves"]), 1)
            self.assertEqual(mod_s["fcurves"][0]["data_path"], "influence")
            self.assertEqual(mod_s["fcurves"][0]["keys"], ANIM_KEYS)

            bm = res["blend_matrix"]
            self.assertEqual([r["mode"] for r in bm],
                             ["REPLACE", "ADD", "SUBTRACT", "MULTIPLY", "COMBINE"])
            for row in bm:
                self.assertTrue(row["match"], (row["mode"], row["diff"]))
                self.assertEqual(row["diff"], [], row["mode"])
            by_mode = {r["mode"]: r for r in bm}
            # 文档口径：COMBINE 默认分支 = lower + (value-default)*infl，在 euler/location 上与 ADD 同式
            self.assertEqual(by_mode["COMBINE"]["pose_digest"], by_mode["ADD"]["pose_digest"])
            for a, b in (("REPLACE", "ADD"), ("REPLACE", "SUBTRACT"),
                         ("REPLACE", "MULTIPLY"), ("ADD", "SUBTRACT"),
                         ("ADD", "MULTIPLY"), ("SUBTRACT", "MULTIPLY")):
                self.assertNotEqual(by_mode[a]["pose_digest"], by_mode[b]["pose_digest"], (a, b))
            self.assertTrue(all(res["mode_pairwise_distinct"].values()))

            st = res["static_influence"]
            self.assertEqual([r["weight"] for r in st], [0.0, 0.25, 0.5, 1.0])
            for row in st:
                self.assertTrue(row["match"], (row["weight"], row["diff"]))
                self.assertEqual(row["diff"], [], row["weight"])
                self.assertAlmostEqual(row["effective"], row["weight"], places=3)
                self.assertAlmostEqual(row["strip_influence"], row["weight"], places=4)

            ramp = res["ramp"]
            self.assertEqual([r["frame"] for r in ramp], [1, 4, 7, 13, 19, 22, 25])
            self.assertEqual([r["expected_eff"] for r in ramp],
                             [0.0, 0.5, 1.0, 1.0, 1.0, 0.5, 0.0])
            for row in ramp:
                self.assertTrue(row["match"], (row["frame"], row["diff"]))
                self.assertEqual(row["diff"], [], row["frame"])

            ar = res["animated_influence"]
            self.assertEqual([r["mode"] for r in ar], ["REPLACE"] * 7 + ["ADD"] * 7)
            self.assertEqual([r["frame"] for r in ar], ANIM_FRAMES * 2)
            self.assertEqual([r["weight"] for r in ar], ANIM_WEIGHTS * 2)
            for row in ar:
                self.assertTrue(row["match"], (row["mode"], row["frame"], row["diff"]))
                self.assertEqual(row["diff"], [], (row["mode"], row["frame"]))
            props = res["animated_props"]
            self.assertEqual([r["frame"] for r in props], ANIM_FRAMES)
            self.assertEqual([r["expected"] for r in props], ANIM_WEIGHTS)
            for row in props:
                self.assertAlmostEqual(row["strip_influence"], row["expected"], places=4)
            self.assertTrue(all(res["animated_effect"].values()))
            self.assertTrue(res["animated_curve"]["slopes_nonuniform"])

            flag = res["flag_semantics"]
            self.assertTrue(flag["flag_off_ignores_curve"], flag["flag_off_diff"])
            self.assertEqual(flag["flag_off_diff"], [])
            self.assertAlmostEqual(flag["flag_off_effective"], 1.0, places=3)
            self.assertTrue(flag["flag_on_ignores_ramp"], flag["flag_on_diff"])
            self.assertEqual(flag["flag_on_diff"], [])
            self.assertAlmostEqual(flag["flag_on_weight_f4"], 0.4125, places=4)
            self.assertTrue(flag["flag_on_differs_ramp_half"])

            info = res["plan_info"]
            self.assertTrue(info["in_nla"])
            self.assertEqual((info["track"], info["strip"]), ("mod_track", "mod_strip"))
            self.assertEqual(info["domain"], "nla_scene")
            self.assertEqual(info["timing_blend_type"], "REPLACE")
            self.assertEqual((info["timing_blend_in"], info["timing_blend_out"]), (0.0, 0.0))
            self.assertIs(info["timing_use_auto_blend"], False)
            self.assertIs(info["timing_use_animated_influence"], True)
            self.assertAlmostEqual(info["timing_influence"], 0.85, places=4)
            bound = res["bound"]
            self.assertTrue(bound["in_nla"])
            self.assertEqual((bound["track"], bound["strip"], bound["slot"]),
                             ("mod_track", "mod_strip", "OBBlendArm"))
            self.assertTrue(bound["slot_matches_arm"])
            self.assertFalse(bound["skip"])
            self.assertFalse(bound["ambiguous"])
            self.assertFalse(bound["timing_differs"])

            srows = res["sampling_rows"]
            self.assertEqual([r["scene_frame"] for r in srows], ANIM_FRAMES)
            self.assertEqual([r["action_frame"] for r in srows], ANIM_FRAMES)
            self.assertEqual([r["weight"] for r in srows], ANIM_WEIGHTS)
            for row in srows:
                self.assertTrue(row["match"], (row["scene_frame"], row["diff"]))
                self.assertEqual(row["diff"], [])
            self.assertTrue(res["context_restored"]["equal"], res["context_restored"]["diff"])
            self.assertEqual(res["context_restored"]["diff"], [])

            rows = res["audit_rows"]
            self.assertEqual([r["label"] for r in rows],
                             ["default_anim_add_f9", "anim_replace_f13", "static_half_f9",
                              "multiply_f9", "ramp_f4", "exception_multiply_f9",
                              "after_exception_f9"])
            self.assertEqual([r["frame"] for r in rows], [9, 13, 9, 9, 4, 9, 9])
            normal = [r for r in rows if not r["inject"]]
            self.assertEqual(len(normal), 6)
            for row in normal:
                tag = row["label"]
                self.assertEqual(row["rc"], 0, (tag, row["raised"], row["stdout_tail"]))
                self.assertEqual(row["raised"], "", tag)
                self.assertTrue(row["report_exists"], tag)
                self.assertEqual(row["selected_arm"], "BlendArm", tag)
                self.assertEqual(row["verdict"], ["OK"], (tag, row["warnings"]))
                self.assertEqual(set(row["warnings"]), {"POSE_NOOP(1/6)", "WEIGHT_LEAK"}, tag)
                self.assertEqual(row["xtalk_rows"], 6, tag)
                self.assertTrue(row["unchanged"], (tag, row["diff"]))
                self.assertEqual(row["diff"], [], tag)
                self.assertTrue(row["scrub_equal"], (tag, row["scrub_diff"]))
                self.assertEqual(row["scrub_diff"], [], tag)
            self.assertEqual(len({r["digest"] for r in normal}), 1)

            by_label = {r["label"]: r for r in rows}
            varying = ("default_anim_add_f9", "anim_replace_f13", "static_half_f9",
                       "multiply_f9", "ramp_f4")
            self.assertEqual(len({by_label[k]["pose_digest"] for k in varying}), len(varying))
            self.assertEqual(by_label["after_exception_f9"]["pose_digest"],
                             by_label["default_anim_add_f9"]["pose_digest"])

            exc = by_label["exception_multiply_f9"]
            self.assertIsNone(exc["rc"])
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])
            self.assertIsNone(exc["digest"])
            self.assertEqual(exc["xtalk_rows"], 0)
            self.assertTrue(exc["unchanged"], exc["diff"])
            self.assertEqual(exc["diff"], [])
            self.assertTrue(exc["scrub_equal"], exc["scrub_diff"])
            self.assertEqual(exc["scrub_diff"], [])

            self.assertTrue(res["final_matches_default"], res["final_diff"])
            self.assertEqual(res["final_diff"], [])


if __name__ == "__main__":
    unittest.main()