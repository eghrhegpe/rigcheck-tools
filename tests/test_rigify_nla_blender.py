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
  约束/IK_FK/清单/姿态，最终恢复基线；
- 额外两条默认静音的 Auto Blend 轨道（108..113 重叠窗）在真实 706 骨 RIG 上验证：
  低轨 cyclic / 高轨非 cyclic 时间映射与直接 Action 全 0 误差；Auto 计划与上下文
  隔离采样全 0 误差；两侧曲线覆盖自动斜坡、单侧高轨回落斜坡且回读仍是旧曲线值、
  时间+影响叠加均与常量权重参考全 706 骨世界矩阵一致；恢复后完整状态与基线相等。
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
                          "actions=6 nla_tracks=5 driver_fcurves=4 "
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
                             ["rig_auto_high", "rig_auto_low", "rig_nla_add",
                              "rig_nla_driver", "rig_nla_swing", "rigify_wave"])
            self.assertEqual((fx["rig_action"], fx["rig_action_slot"], fx["meta_action"]),
                             ("rig_nla_driver", "OBRIG-Metarig", None))
            self.assertEqual(fx["rig_tracks"],
                             ["rig_wave_track", "rig_nla_swing_track",
                              "rig_nla_add_track", "rig_auto_low_track",
                              "rig_auto_high_track"])
            self.assertEqual(fx["driver_fcurve_count"], 4)
            self.assertEqual(sorted(fx["driver_fcurves"]), sorted([
                'animation_data.nla_tracks["rig_nla_swing_track"]'
                '.strips["rig_nla_swing_strip"].strip_time',
                'animation_data.nla_tracks["rig_nla_add_track"]'
                '.strips["rig_nla_add_strip"].strip_time',
                'animation_data.nla_tracks["rig_auto_low_track"]'
                '.strips["rig_auto_low_strip"].strip_time',
                'animation_data.nla_tracks["rig_auto_high_track"]'
                '.strips["rig_auto_high_strip"].strip_time']))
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
            auto_lo_s = strips["rig_auto_low_track"]
            auto_hi_s = strips["rig_auto_high_track"]
            self.assertEqual((auto_lo_s["action"], auto_lo_s["blend_type"],
                              auto_lo_s["scale"], auto_lo_s["frame_start"],
                              auto_lo_s["frame_end"], auto_lo_s["use_animated_time"],
                              auto_lo_s["use_animated_time_cyclic"],
                              auto_lo_s["use_animated_influence"]),
                             ("rig_auto_low", "REPLACE", 0.5, 101.0, 113.0,
                              True, True, False))
            self.assertEqual((auto_hi_s["action"], auto_hi_s["blend_type"],
                              auto_hi_s["scale"], auto_hi_s["frame_start"],
                              auto_hi_s["frame_end"], auto_hi_s["use_animated_time"],
                              auto_hi_s["use_animated_time_cyclic"],
                              auto_hi_s["use_animated_influence"]),
                             ("rig_auto_high", "ADD", 0.5, 108.0, 120.0,
                              True, False, False))
            for auto_s in (auto_lo_s, auto_hi_s):
                self.assertEqual((auto_s["action_frame_start"],
                                  auto_s["action_frame_end"]),
                                 (1.0, 25.0))
            lo_infl = [k for k in auto_lo_s["fcurves"]
                       if k["data_path"] == "influence"][0]
            hi_infl = [k for k in auto_hi_s["fcurves"]
                       if k["data_path"] == "influence"][0]
            self.assertEqual([[k[0], k[1]] for k in lo_infl["keys"]],
                             [[101.0, 0.2], [108.0, 0.2], [113.0, 0.8],
                              [120.0, 0.8]])
            self.assertEqual([[k[0], k[1]] for k in hi_infl["keys"]],
                             [[101.0, 0.9], [108.0, 0.9], [113.0, 0.1],
                              [120.0, 0.1]])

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

            aa = res["auto_anim"]
            self.assertEqual(aa["frames"], [108, 109, 110, 111, 112, 113])
            ts = aa["stats"]["time_raw_vs_direct"]
            self.assertEqual(ts["matrix_abs"]["max"], 0.0)
            self.assertEqual(ts["translation_mm"]["max"], 0.0)
            self.assertGreater(ts["n_numeric"], 100000)
            time_rows = {(r["key"], r["frame"]): r for r in aa["time_rows"]}
            self.assertEqual(len(aa["time_rows"]), 12)
            low_time_rows = [time_rows[("low", f)] for f in aa["frames"]]
            high_time_rows = [time_rows[("high", f)] for f in aa["frames"]]
            self.assertEqual([r["strip_time"] for r in low_time_rows],
                             [25.0, 26.0, 27.0, 28.0, 29.0, 30.0])
            self.assertEqual([r["mapped"] for r in low_time_rows],
                             [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
            self.assertEqual([r["clamped"] for r in low_time_rows],
                             [1.0, 1.0, 2.0, 3.0, 4.0, 5.0])
            self.assertEqual([r["strip_time"] for r in high_time_rows],
                             [4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
            self.assertEqual([r["mapped"] for r in high_time_rows],
                             [4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
            for row in aa["time_rows"]:
                self.assertLessEqual(row["world_max"], 1e-6, row)

            auto_plans = aa["plans"]
            for key, track, strip in (
                    ("low", "rig_auto_low_track", "rig_auto_low_strip"),
                    ("high", "rig_auto_high_track", "rig_auto_high_strip")):
                p = auto_plans[key]
                self.assertEqual((p["in_nla"], p["track"], p["strip"], p["domain"],
                                  p["ambiguous"], p["timing_differs"]),
                                 (True, track, strip, "nla_animated_scene",
                                  False, False), key)
                self.assertTrue(p["timing"]["use_animated_time"], key)
                self.assertTrue(p["timing"]["use_animated_time_cyclic"] == (key == "low"),
                                key)
                self.assertFalse(p["timing"]["use_animated_influence"], key)
                self.assertFalse(p["timing"]["use_auto_blend"], key)
            self.assertEqual(auto_plans["low"]["window"], list(range(101, 114)))
            self.assertEqual(auto_plans["high"]["window"], list(range(108, 121)))
            self.assertEqual(len(aa["ctx_rows"]), 12)
            for row in aa["ctx_rows"]:
                self.assertEqual(row["world_max"], 0.0, row)
            for rec in aa["ctx_restored"]:
                self.assertTrue(rec["equal"], rec)
                self.assertEqual(rec["diff"], [], rec)
                st = rec["state"]
                self.assertTrue(st["equal"] and st["semantic_equal"]
                                and st["pose_equal"], st)
                self.assertEqual(st["semantic_diff"], [])
                self.assertEqual(st["pose_diff"], [])

            infl_rows = aa["rows_influence"]
            self.assertEqual([r["frame"] for r in infl_rows], aa["frames"])
            self.assertEqual(len({r["pose_digest"] for r in infl_rows}), 6)
            for row in infl_rows:
                self.assertLessEqual(row["world_vs_curve_max"], 1e-6, row)
                self.assertGreater(row["world_vs_ramp_max"], 1e-3, row)
                self.assertEqual((row["blend_in_low"], row["blend_out_low"],
                                  row["blend_in_high"], row["blend_out_high"]),
                                 (0.0, 5.0, 5.0, 0.0), row)
                self.assertAlmostEqual(row["strip_infl_low"], row["curve_low"],
                                       places=4)
                self.assertAlmostEqual(row["strip_infl_high"], row["curve_high"],
                                       places=4)

            one_rows = aa["rows_one_side"]
            self.assertEqual([r["frame"] for r in one_rows], aa["frames"])
            self.assertEqual(len({r["pose_digest"] for r in one_rows}), 6)
            for row in one_rows:
                self.assertLessEqual(row["world_vs_expected_max"], 1e-6, row)
                self.assertGreater(row["world_vs_stale_readback_max"], 1e-3, row)
                self.assertAlmostEqual(row["strip_infl_low"], 0.8, places=4)
                self.assertAlmostEqual(row["high_curve_readback"],
                                       row["curve_high_expected"], places=4)

            time_infl_rows = aa["rows_time"]
            self.assertEqual([r["frame"] for r in time_infl_rows], aa["frames"])
            self.assertEqual(len({r["pose_digest"] for r in time_infl_rows}), 6)
            self.assertEqual([r["mapped_low"] for r in time_infl_rows],
                             [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
            self.assertEqual([r["mapped_high"] for r in time_infl_rows],
                             [4.0, 5.0, 6.0, 7.0, 8.0, 9.0])
            for row in time_infl_rows:
                self.assertLessEqual(row["world_vs_ref_max"], 1e-6, row)
                self.assertAlmostEqual(row["strip_time_low"],
                                       row["expected_strip_time_low"], places=3)
                self.assertAlmostEqual(row["strip_time_high"],
                                       row["expected_strip_time_high"], places=3)
            rs = aa["restored_state"]
            self.assertTrue(rs["equal"] and rs["full_equal"]
                            and rs["semantic_equal"] and rs["pose_equal"], rs)
            self.assertEqual(rs["semantic_diff"], [])
            self.assertEqual(rs["pose_diff"], [])
            self.assertEqual(rs["semantic_digest_before"],
                             rs["semantic_digest_after"])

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