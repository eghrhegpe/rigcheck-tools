# -*- coding: utf-8 -*-
"""真实 Rigify 混合资产上的 NLA 组合求值验收回归。

真实 Rigify 706 骨 RIG + 159 骨 Metarig 上挂 3 轨 NLA（底层 wave + 上层 swing
Cyclic Animated Strip Time REPLACE + add ADD）与仅含 2 条 strip_time 曲线的
active driver Action：
- 关闭 influence 且临时 REPLACE 时，隔离 NLA 与直接 Action 的时间映射在全部
  706 骨世界矩阵上误差为 0（含 cyclic 回卷帧 125/137 与小数 strip_time）；
- 默认 influence 下 ActionEvaluationContext 采样 vs 隔离 NLA 求值全 706 骨 0 误差，
  退出后完整状态一致；
- 11 个采样帧全栈姿态指纹两两不同；
- RIG / Metarig / 循环回卷帧 125 / 异常注入 / 恢复：5 次审计均不改变 NLA/曲线/
  约束/IK_FK/清单/姿态，最终恢复基线。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_rigify_nla_fixture.py"
PROBE = ROOT / "tests" / "rigify_nla_probe.py"
TESTS = ["f_pinky.03.R", "hand_fk.R", "upper_arm_fk.R",
         "spine_fk.002", "neck", "thigh_fk.L"]
SWING_INFL = [[101.0, 0.8], [113.0, 0.3], [125.0, 0.9], [137.0, 0.4], [149.0, 0.15]]
ADD_INFL = [[101.0, 0.25], [113.0, 0.85], [125.0, 0.4], [137.0, 0.75], [149.0, 0.55]]


class TestRigifyNlaBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_real_rigify_mixed_asset_nla_combo_evaluation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "rigify_nla.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=180, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-4000:])
            self.assertIn("armatures=2 asset_meshes=16 bones_rig=706 bones_meta=159 "
                          "actions=4 nla_tracks=3 driver_fcurves=2 "
                          "widget_collections=1 ui_texts=1", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=600, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("RIGIFY_NLA_PROBE OK", log)

            res = json.loads((Path(td) / "rigify_nla_result.json").read_text(encoding="utf-8"))
            fx = res["fixture"]
            self.assertEqual(fx["armatures"], ["Metarig", "RIG-Metarig"])
            self.assertEqual(fx["bones"], {"RIG-Metarig": 706, "Metarig": 159})
            for name in ("RIG-Metarig", "Metarig"):
                self.assertEqual(len(fx["meshes"][name]), 8, name)
            self.assertFalse(set(fx["meshes"]["RIG-Metarig"]) & set(fx["meshes"]["Metarig"]))
            self.assertEqual(fx["actions"],
                             ["rig_nla_add", "rig_nla_driver", "rig_nla_swing", "rigify_wave"])
            self.assertEqual((fx["rig_action"], fx["rig_action_slot"], fx["meta_action"]),
                             ("rig_nla_driver", "OBRIG-Metarig", None))
            self.assertEqual(fx["rig_tracks"],
                             ["rig_wave_track", "rig_nla_swing_track", "rig_nla_add_track"])
            self.assertEqual(fx["driver_fcurve_count"], 2)
            self.assertEqual(sorted(fx["driver_fcurves"]), sorted([
                'animation_data.nla_tracks["rig_nla_swing_track"]'
                '.strips["rig_nla_swing_strip"].strip_time',
                'animation_data.nla_tracks["rig_nla_add_track"]'
                '.strips["rig_nla_add_strip"].strip_time']))
            self.assertGreaterEqual(fx["rig_constraint_bones"], 300)
            self.assertEqual(sorted(fx["rig_ik_fk"]),
                             ["thigh_parent.L", "thigh_parent.R",
                              "upper_arm_parent.L", "upper_arm_parent.R"])
            self.assertEqual(fx["widget_collections"], ["WGTS_Metarig"])
            self.assertEqual(fx["ui_texts"], ["RIG-Metarig_ui.py"])
            self.assertEqual(fx["range"], [1, 149])
            self.assertEqual(fx["scene_frame"], [113, 0.0])
            self.assertGreater(fx["rig_non_identity"], 0)
            self.assertGreaterEqual(fx["meta_non_identity"], 2)

            strips = fx["rig_strips"]
            wave_s = strips["rig_wave_track"]
            swing_s = strips["rig_nla_swing_track"]
            add_s = strips["rig_nla_add_track"]
            self.assertEqual((wave_s["action"], wave_s["blend_type"], wave_s["scale"],
                              wave_s["frame_start"], wave_s["frame_end"],
                              wave_s["use_animated_time"], wave_s["use_animated_influence"]),
                             ("rigify_wave", "REPLACE", 2.0, 101.0, 149.0, False, False))
            self.assertEqual((swing_s["action"], swing_s["blend_type"],
                              swing_s["use_animated_time"], swing_s["use_animated_time_cyclic"],
                              swing_s["use_animated_influence"], swing_s["slot"]),
                             ("rig_nla_swing", "REPLACE", True, True, True, "OBRIG-Metarig"))
            self.assertEqual((add_s["action"], add_s["blend_type"],
                              add_s["use_animated_time"], add_s["use_animated_time_cyclic"],
                              add_s["use_animated_influence"], add_s["slot"]),
                             ("rig_nla_add", "ADD", True, False, True, "OBRIG-Metarig"))
            for s in (swing_s, add_s):
                self.assertEqual((s["frame_start"], s["frame_end"],
                                  s["action_frame_start"], s["action_frame_end"]),
                                 (101.0, 149.0, 1.0, 25.0))
                self.assertFalse(s["mute"])
            sw_infl = [k for k in swing_s["fcurves"] if k["data_path"] == "influence"][0]
            ad_infl = [k for k in add_s["fcurves"] if k["data_path"] == "influence"][0]
            self.assertEqual([[k[0], k[1]] for k in sw_infl["keys"]], SWING_INFL)
            self.assertEqual([[k[0], k[1]] for k in ad_infl["keys"]], ADD_INFL)

            plans = res["plans"]
            for key, track, strip in (("swing", "rig_nla_swing_track", "rig_nla_swing_strip"),
                                      ("add", "rig_nla_add_track", "rig_nla_add_strip")):
                p = plans[key]
                self.assertTrue(p["in_nla"], key)
                self.assertEqual((p["track"], p["strip"], p["domain"], p["ambiguous"],
                                  p["timing_differs"]),
                                 (track, strip, "nla_animated_scene", False, False), key)
                self.assertTrue(p["timing"]["use_animated_time"], key)
                self.assertTrue(p["timing"]["use_animated_influence"], key)
                self.assertEqual(p["window"], [101, 102, 148, 149], key)
            self.assertEqual(plans["swing"]["timing"]["use_animated_time_cyclic"], True)
            self.assertEqual(plans["add"]["timing"]["use_animated_time_cyclic"], False)
            self.assertEqual((plans["swing"]["timing"]["blend_type"],
                              plans["add"]["timing"]["blend_type"]), ("REPLACE", "ADD"))

            for key in ("swing", "add"):
                b = res["ctx_bounds"][key]
                self.assertTrue(b["slot_matches_arm"], key)
                self.assertFalse(b["skip"], key)
                self.assertTrue(b["animated_time_driver_kept"], key)
            for rec in res["ctx_restored"]:
                self.assertTrue(rec["equal"], (rec["plan"], rec["diff"]))
                st = rec["state"]
                self.assertTrue(st["equal"] and st["semantic_equal"] and st["pose_equal"],
                                (rec["plan"], st))
                self.assertEqual(st["semantic_diff"], [], rec["plan"])
                self.assertEqual(st["pose_diff"], [], rec["plan"])
                self.assertEqual(st["semantic_digest_before"],
                                 st["semantic_digest_after"], rec["plan"])
                for axis in ("basis", "world"):
                    self.assertLessEqual(st["pose_max_abs"].get(axis, 0.0), 5e-4,
                                         (rec["plan"], axis))

            st = res["stats"]
            for name in ("timeonly_raw_vs_direct", "context_vs_raw"):
                s = st[name]
                self.assertEqual(s["matrix_abs"]["max"], 0.0, name)
                self.assertEqual(s["translation_mm"]["max"], 0.0, name)
                self.assertGreater(s["n_numeric"], 200000, name)
            for g, s in st["context_vs_raw_by_group"].items():
                self.assertEqual(s["matrix_abs"]["max"], 0.0, g)
                self.assertEqual(s["translation_mm"]["max"], 0.0, g)
            self.assertEqual(len(res["timeonly_rows"]), 22)
            for row in res["timeonly_rows"]:
                self.assertLessEqual(row["world_max"], 1e-6, row)
            by_key_frame = {(r["plan"], r["frame"]): r for r in res["timeonly_rows"]}
            self.assertEqual((by_key_frame[("swing", 125)]["strip_time"],
                              by_key_frame[("swing", 125)]["mapped"],
                              by_key_frame[("swing", 125)]["clamped"]), (25.0, 0.0, 1.0))
            self.assertEqual((by_key_frame[("swing", 137)]["mapped"],
                              by_key_frame[("swing", 137)]["clamped"]), (12.0, 12.0))
            self.assertEqual((by_key_frame[("add", 113)]["strip_time"],
                              by_key_frame[("add", 113)]["mapped"]), (5.5, 5.5))

            self.assertEqual(len(res["sampling_rows"]), 22)
            for row in res["sampling_rows"]:
                self.assertEqual(row["world_max"], 0.0, row)
                self.assertAlmostEqual(row["influence"], row["influence_expected"], places=3)

            full = res["fullstack_rows"]
            self.assertEqual([r["frame"] for r in full],
                             [101, 105, 110, 113, 117, 124, 125, 126, 137, 148, 149])
            self.assertEqual(res["fullstack_distinct_digests"], len(full))
            self.assertGreaterEqual(min(r["non_identity"] for r in full), 5)
            dig_by_frame = {r["frame"]: r["pose_digest"] for r in full}

            rows = res["audit_rows"]
            calls = {c["label"]: c for c in rows}
            self.assertEqual([c["label"] for c in rows],
                             ["rig_default_113", "meta_default_113", "rig_cyclic_125",
                              "rig_exception_113", "rig_after_113"])
            normal = [c for c in rows if not c["inject"]]
            self.assertEqual(len(normal), 4)
            for c in normal:
                tag = c["label"]
                want = c["want_arm"]
                other = "Metarig" if want == "RIG-Metarig" else "RIG-Metarig"
                self.assertEqual(c["rc"], 0, (tag, c["raised"], c["stdout_tail"]))
                self.assertEqual(c["raised"], "", tag)
                self.assertTrue(c["report_exists"], tag)
                self.assertEqual(c["selected_arm"], want, tag)
                self.assertEqual(c["other_armatures"], [other], tag)
                self.assertEqual(c["verdict"], ["OK"], (tag, c["verdict"], c["warnings"]))
                self.assertEqual(c["warnings"], ["WEIGHT_LEAK"], (tag, c["warnings"]))
                self.assertEqual(c["pose_noop"], [], tag)
                self.assertEqual(c["xtalk_bones"], TESTS, tag)
                self.assertEqual(c["xtalk_rows"], 6, tag)
                self.assertEqual(c["stretch_rows"], 6, tag)
                self.assertFalse(c["skipped_stdout"], tag)
                self.assertTrue(c["unchanged"], (tag, c["diff"]))
                self.assertEqual(c["diff"], [], tag)
                self.assertTrue(c["scrub_equal"], (tag, c["scrub_diff"]))
                self.assertEqual(c["scrub_diff"], [], tag)
                for st in (c["state_after"], c["state_scrubbed"]):
                    self.assertTrue(st["equal"] and st["semantic_equal"]
                                    and st["pose_equal"], (tag, st))
                    self.assertEqual(st["semantic_diff"], [], tag)
                    self.assertEqual(st["pose_diff"], [], tag)
                    self.assertEqual(st["semantic_digest_before"],
                                     st["semantic_digest_after"], tag)
                    for axis in ("basis", "world"):
                        self.assertLessEqual(st["pose_max_abs"].get(axis, 0.0), 5e-4,
                                             (tag, axis))

            self.assertEqual(calls["meta_default_113"]["pose_digest"], dig_by_frame[113])
            self.assertEqual(calls["rig_cyclic_125"]["pose_digest"], dig_by_frame[125])
            self.assertEqual(calls["rig_default_113"]["pose_digest"],
                             calls["rig_after_113"]["pose_digest"])

            exc = calls["rig_exception_113"]
            self.assertIsNone(exc["rc"])
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])
            self.assertIsNone(exc["selected_arm"])
            self.assertIsNone(exc["verdict"])
            self.assertIsNone(exc["warnings"])
            self.assertEqual((exc["xtalk_rows"], exc["stretch_rows"]), (0, 0))
            self.assertTrue(exc["unchanged"], exc["diff"])
            self.assertEqual(exc["diff"], [])
            self.assertTrue(exc["scrub_equal"], exc["scrub_diff"])
            for st in (exc["state_after"], exc["state_scrubbed"]):
                self.assertTrue(st["equal"] and st["semantic_equal"] and st["pose_equal"], st)
                self.assertEqual(st["semantic_diff"], [])
                self.assertEqual(st["pose_diff"], [])

            self.assertTrue(res["final"]["equal"], res["final"]["diff"])
            self.assertEqual(res["final"]["diff"], [])
            self.assertTrue(res["final"]["state"]["equal"], res["final"]["state"])
            self.assertEqual(res["final"]["state"]["semantic_digest_before"],
                             res["final"]["state"]["semantic_digest_after"])


if __name__ == "__main__":
    unittest.main()