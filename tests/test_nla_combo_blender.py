# -*- coding: utf-8 -*-
"""NLA 复杂组合（Auto Blend + 多轨 Animated Strip Time/Influence）真实 Blender 回归。

ComboArm 夹具（18 骨全 XYZ、7 网格、5 Track、6 Action）验证：
- 相邻重叠 Strip 的 Auto Blend 权重与逐 Strip 交叉淡入（每条 Strip 各自按跨轨重叠计算）；
- 多轨时间栈：base/mid(cyclic + Animated Influence)/top(ADD + Animated Influence)；
- 以 Blender 最终姿态为参考，对全 18 骨世界矩阵统计 mean/P95/P99/max 误差，
  按 boundary / cyclic_wrap / anomaly_out_of_range / regular 帧组单列；
- ActionEvaluationContext 采样与恢复、全栈公式合成一致性；
- 6 种 NLA 状态运行 bind_audit 的快照隔离、跨帧回刷、摘要一致与异常恢复。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_nla_combo_fixture.py"
PROBE = ROOT / "tests" / "nla_combo_probe.py"
AUTO_FRAMES = [1, 4, 7, 8, 9, 10, 11, 12, 13, 14, 17, 18]
MID_TIME = [[101.0, 3.0], [113.0, 11.0], [125.0, 25.0], [137.0, 37.0], [149.0, 49.0]]
MID_INFL = [[101.0, 0.75], [113.0, 0.25], [125.0, 0.9], [137.0, 0.5], [149.0, 0.15]]
TOP_INFL = [[101.0, 0.2], [113.0, 0.8], [125.0, 0.35], [137.0, 0.9], [149.0, 0.6]]


class TestNlaComboBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_nla_combo_time_influence_auto_blend_and_audit(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "nla_combo.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=180, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-4000:])
            self.assertIn("armatures=1 meshes=7 bones=18 actions=6 nla_tracks=5 "
                          "auto_blend_tracks=2 animated_time_tracks=3 "
                          "animated_influence_tracks=2 cyclic_track=1", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=600, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("NLA_COMBO_PROBE OK", log)

            res = json.loads((Path(td) / "nla_combo_result.json").read_text(encoding="utf-8"))

            fx = res["fixture"]
            self.assertEqual(fx["armatures"], ["ComboArm"])
            self.assertEqual((fx["meshes"], fx["bones"], fx["modes"]), (7, 18, ["XYZ"]))
            self.assertEqual(fx["actions"], [
                "combo_auto_high", "combo_auto_low", "combo_driver",
                "combo_layer_base", "combo_layer_mid", "combo_layer_top"])
            self.assertEqual(fx["tracks"], [
                "layer_base_track", "layer_mid_track", "layer_top_track",
                "auto_low_track", "auto_high_track"])
            self.assertEqual(fx["driver_fcurve_count"], 3)
            self.assertEqual(fx["default_frame"], [113, 0.0])

            anim = res["default_anim"]
            self.assertEqual((anim["action"], anim["action_slot"], anim["use_nla"]),
                             ("combo_driver", "OBComboArm", True))
            tracks = anim["tracks"]
            self.assertEqual([t["mute"] for t in tracks],
                             [False, False, False, True, True])
            strips = {t["name"]: t["strips"][0] for t in tracks}
            mid_s = strips["layer_mid_track"]
            top_s = strips["layer_top_track"]
            base_s = strips["layer_base_track"]
            self.assertEqual((base_s["action"], base_s["blend_type"],
                              base_s["use_animated_time"], base_s["use_animated_time_cyclic"],
                              base_s["use_animated_influence"]),
                             ("combo_layer_base", "REPLACE", True, False, False))
            self.assertEqual((mid_s["action"], mid_s["blend_type"],
                              mid_s["use_animated_time"], mid_s["use_animated_time_cyclic"],
                              mid_s["use_animated_influence"]),
                             ("combo_layer_mid", "REPLACE", True, True, True))
            self.assertEqual((top_s["action"], top_s["blend_type"],
                              top_s["use_animated_time"], top_s["use_animated_time_cyclic"],
                              top_s["use_animated_influence"]),
                             ("combo_layer_top", "ADD", True, False, True))
            self.assertEqual((base_s["frame_start"], base_s["frame_end"],
                              base_s["action_frame_start"], base_s["action_frame_end"]),
                             (101.0, 149.0, 1.0, 25.0))
            self.assertEqual([k["data_path"] for k in mid_s["fcurves"] if k["keys"]],
                             ["influence"])
            mid_infl = [k for k in mid_s["fcurves"] if k["data_path"] == "influence"][0]
            top_infl = [k for k in top_s["fcurves"] if k["data_path"] == "influence"][0]
            self.assertEqual([[k[0], k[1]] for k in mid_infl["keys"]], MID_INFL)
            self.assertEqual([[k[0], k[1]] for k in top_infl["keys"]], TOP_INFL)
            low_s, high_s = strips["auto_low_track"], strips["auto_high_track"]
            self.assertEqual((low_s["action"], low_s["blend_type"], low_s["use_auto_blend"],
                              low_s["frame_start"], low_s["frame_end"],
                              low_s["action_frame_start"], low_s["action_frame_end"]),
                             ("combo_auto_low", "REPLACE", True, 1.0, 13.0, 1.0, 13.0))
            self.assertEqual((high_s["action"], high_s["blend_type"], high_s["use_auto_blend"],
                              high_s["frame_start"], high_s["frame_end"],
                              high_s["action_frame_start"], high_s["action_frame_end"]),
                             ("combo_auto_high", "ADD", True, 8.0, 18.0, 1.0, 11.0))
            self.assertFalse(low_s["mute"] or high_s["mute"])
            # driver 三条 strip_time 曲线均存在
            self.assertEqual(sorted(k["data_path"] for k in anim["action_fcurves"]),
                             sorted([
                                 'animation_data.nla_tracks["layer_base_track"]'
                                 '.strips["layer_base_strip"].strip_time',
                                 'animation_data.nla_tracks["layer_mid_track"]'
                                 '.strips["layer_mid_strip"].strip_time',
                                 'animation_data.nla_tracks["layer_top_track"]'
                                 '.strips["layer_top_strip"].strip_time']))

            auto_rows = res["auto"]["rows"]
            self.assertEqual([row["frame"] for row in auto_rows], AUTO_FRAMES)
            for row in auto_rows:
                tag = row["frame"]
                self.assertTrue(row["match"], (tag, row["diff"]))
                self.assertEqual(row["diff"], [], tag)
                self.assertEqual(row["cfg"]["low_blend_in"], 0.0, tag)
                self.assertEqual(row["cfg"]["low_blend_out"], 5.0, tag)
                self.assertEqual(row["cfg"]["high_blend_in"], 5.0, tag)
                self.assertEqual(row["cfg"]["high_blend_out"], 0.0, tag)
                self.assertAlmostEqual(row["obs_low"], row["exp_low"], places=4)
                self.assertAlmostEqual(row["obs_high"], row["exp_high"], places=4)
            by_frame = {row["frame"]: row for row in auto_rows}
            self.assertEqual([by_frame[f]["w_low"] for f in (8, 9, 10, 11, 12, 13)],
                             [1.0, 0.8, 0.6, 0.4, 0.2, 0.0])
            self.assertEqual([by_frame[f]["w_high"] for f in (8, 9, 10, 11, 12, 13)],
                             [0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
            self.assertEqual(by_frame[1]["w_high"], 0.0)
            self.assertEqual(by_frame[18]["w_low"], 0.0)

            flags = res["auto"]["flag_rows"]
            self.assertEqual((flags["both_on"]["cfg"]["low_blend_out"],
                              flags["both_on"]["cfg"]["high_blend_in"]), (5.0, 5.0))
            self.assertEqual((flags["only_low_flag"]["cfg"]["low_blend_out"],
                              flags["only_low_flag"]["cfg"]["high_blend_in"]), (5.0, 0.0))
            self.assertEqual((flags["only_high_flag"]["cfg"]["low_blend_out"],
                              flags["only_high_flag"]["cfg"]["high_blend_in"]), (0.0, 5.0))
            self.assertEqual((flags["both_off"]["cfg"]["low_blend_out"],
                              flags["both_off"]["cfg"]["high_blend_in"]), (0.0, 0.0))
            self.assertAlmostEqual(flags["both_on"]["low_thigh_x"], 0.13549, places=4)
            self.assertAlmostEqual(flags["both_on"]["high_arm_x"], 0.00731, places=4)
            self.assertAlmostEqual(flags["only_low_flag"]["low_thigh_x"], 0.13549, places=4)
            self.assertAlmostEqual(flags["only_low_flag"]["high_arm_x"], 0.01828, places=4)
            self.assertAlmostEqual(flags["only_high_flag"]["low_thigh_x"], 0.22581, places=4)
            self.assertAlmostEqual(flags["only_high_flag"]["high_arm_x"], 0.00731, places=4)
            self.assertAlmostEqual(flags["both_off"]["low_thigh_x"], 0.22581, places=4)
            self.assertAlmostEqual(flags["both_off"]["high_arm_x"], 0.01828, places=4)
            self.assertTrue(flags["both_on_differs_no_ramp"])
            self.assertFalse(flags["no_ramp_same_digest"])
            self.assertEqual(len({flags[k]["pose_digest"] for k in
                                  ("both_on", "only_low_flag", "only_high_flag", "both_off")}), 4)

            plans = res["plans"]
            for key, trk, stp in (("base", "layer_base_track", "layer_base_strip"),
                                  ("mid", "layer_mid_track", "layer_mid_strip"),
                                  ("top", "layer_top_track", "layer_top_strip")):
                p = plans[key]
                self.assertTrue(p["in_nla"], key)
                self.assertEqual((p["track"], p["strip"]), (trk, stp), key)
                self.assertEqual(p["domain"], "nla_animated_scene", key)
                self.assertFalse(p["ambiguous"], key)
                self.assertFalse(p["timing_differs"], key)
                self.assertTrue(p["timing"]["use_animated_time"], key)
                self.assertEqual((p["timing"]["frame_start"], p["timing"]["frame_end"],
                                  p["timing"]["action_frame_start"],
                                  p["timing"]["action_frame_end"]),
                                 (101.0, 149.0, 1.0, 25.0), key)
                self.assertEqual(p["window"], [101, 102, 103, 148, 149], key)
            self.assertFalse(plans["base"]["timing"]["use_animated_time_cyclic"])
            self.assertFalse(plans["base"]["timing"]["use_animated_influence"])
            self.assertTrue(plans["mid"]["timing"]["use_animated_time_cyclic"])
            self.assertTrue(plans["mid"]["timing"]["use_animated_influence"])
            self.assertFalse(plans["top"]["timing"]["use_animated_time_cyclic"])
            self.assertTrue(plans["top"]["timing"]["use_animated_influence"])

            for key, b in res["ctx_bounds"].items():
                self.assertTrue(b["in_nla"], key)
                self.assertEqual((b["track"], b["strip"], b["slot"]),
                                 (plans[key]["track"], plans[key]["strip"], "OBComboArm"), key)
                self.assertTrue(b["slot_matches_arm"], key)
                self.assertFalse(b["skip"], key)
                self.assertFalse(b["ambiguous"], key)
                self.assertFalse(b["timing_differs"], key)
                self.assertTrue(b["animated_time_driver_kept"], key)
            for row in res["ctx_restored"]:
                self.assertTrue(row["equal"], (row["plan"], row["diff"]))
                self.assertEqual(row["diff"], [], row["plan"])
                st = row["state"]
                self.assertTrue(st["equal"] and st["semantic_equal"] and st["pose_equal"],
                                (row["plan"], st))
                self.assertEqual(st["semantic_diff"], [], row["plan"])
                self.assertEqual(st["pose_diff"], [], row["plan"])
                self.assertEqual(st["semantic_digest_before"],
                                 st["semantic_digest_after"], row["plan"])
                self.assertLessEqual(max(st["pose_max_abs"].values()), 1e-4, row["plan"])

            srows = res["sampling_rows"]
            self.assertEqual(len(srows), 147)
            for row in srows:
                tag = (row["plan"], row["scene_frame"])
                self.assertTrue(row["strip_time_matches_driver"], tag)
                self.assertLessEqual(abs(row["influence"] - row["influence_expected"]),
                                     1e-3, tag)
                self.assertLessEqual(row["raw_vs_direct_local_max"], 1e-4, tag)
                self.assertLessEqual(row["raw_vs_direct_world"], 1e-4, tag)
                self.assertEqual(row["ctx_vs_raw_local_max"], 0.0, tag)
                self.assertTrue(row["ctx_action_frame_is_none"], tag)
                self.assertEqual(row["ctx_domain"], "nla_animated_scene", tag)
            lookup = {(r["plan"], r["scene_frame"]): r for r in srows}
            self.assertEqual((lookup[("base", 102)]["strip_time"],
                              lookup[("base", 102)]["mapped_action_frame"]), (1.5, 1.5))
            self.assertEqual((lookup[("mid", 101)]["strip_time"],
                              lookup[("mid", 101)]["mapped_action_frame"],
                              lookup[("mid", 101)]["direct_action_frame"]), (3.0, 2.0, 2.0))
            self.assertEqual((lookup[("mid", 125)]["strip_time"],
                              lookup[("mid", 125)]["mapped_action_frame"],
                              lookup[("mid", 125)]["direct_action_frame"]), (25.0, 0.0, 1.0))
            self.assertEqual((lookup[("mid", 126)]["mapped_action_frame"],
                              lookup[("mid", 137)]["mapped_action_frame"],
                              lookup[("mid", 149)]["mapped_action_frame"]), (1.0, 12.0, 0.0))
            self.assertEqual((lookup[("top", 117)]["strip_time"],
                              lookup[("top", 117)]["mapped_action_frame"]), (9.5, 9.5))
            self.assertAlmostEqual(lookup[("mid", 101)]["influence"], 0.75, places=4)
            self.assertAlmostEqual(lookup[("mid", 125)]["influence"], 0.9, places=4)
            self.assertAlmostEqual(lookup[("top", 149)]["influence"], 0.6, places=4)

            groups = res["frame_groups"]
            self.assertEqual(groups["boundary"], [101, 149])
            self.assertEqual(groups["cyclic_wrap"], [124, 125, 126, 148, 149])
            self.assertEqual(groups["anomaly_out_of_range"], [125, 149])
            self.assertEqual(len(groups["regular"]), 43)
            self.assertTrue(all(f not in groups["regular"] for f in
                                (101, 124, 125, 126, 148, 149)))

            stats = res["stats"]
            rvd = stats["raw_vs_direct"]
            self.assertLessEqual(rvd["matrix_abs"]["p95"], 1e-5)
            self.assertLessEqual(rvd["matrix_abs"]["p99"], 1e-5)
            self.assertLessEqual(rvd["matrix_abs"]["max"], 1e-5)
            self.assertLessEqual(rvd["translation_mm"]["max"], 0.01)
            for g in ("boundary", "cyclic_wrap", "anomaly_out_of_range", "regular"):
                v = stats["raw_vs_direct_by_group"][g]
                self.assertLessEqual(v["matrix_abs"]["max"], 1e-5, g)
                self.assertLessEqual(v["translation_mm"]["max"], 0.01, g)
            cvr = stats["context_vs_raw"]
            self.assertEqual(cvr["matrix_abs"]["max"], 0.0)
            self.assertEqual(cvr["translation_mm"]["max"], 0.0)
            cvd = stats["context_vs_direct"]
            self.assertLessEqual(cvd["matrix_abs"]["max"], 1e-5)
            self.assertLessEqual(cvd["translation_mm"]["max"], 0.01)
            naive = stats["mid_naive_ignore_cyclic"]
            self.assertGreater(naive["matrix_abs"]["max"], 0.5)
            self.assertGreater(naive["translation_mm"]["max"], 200.0)
            self.assertGreater(stats["mid_naive_ignore_cyclic_focus"]["matrix_abs"]["max"], 0.3)
            comp = stats["fullstack_vs_composite"]
            self.assertLessEqual(comp["matrix_abs"]["max"], 1e-5)
            self.assertLessEqual(comp["translation_mm"]["max"], 0.01)
            for row in res["composite_rows"]:
                self.assertTrue(row["raw_local_equal"], (row["frame"], row["raw_local_diff"]))
                self.assertEqual(row["raw_local_diff"], [], row["frame"])
                self.assertTrue(row["apply_local_equal"], (row["frame"], row["apply_local_diff"]))
                self.assertLessEqual(row["world_max"], 1e-5, row["frame"])
            worst_naive = max(res["mid_naive_rows"], key=lambda row: row["matrix_max"])
            self.assertEqual(worst_naive["frame"], 133)
            self.assertEqual(worst_naive["mapped"], 8.0)
            self.assertEqual(worst_naive["naive_clamped"], 25.0)
            self.assertGreater(worst_naive["matrix_max"], 0.5)

            rows = res["audit_rows"]
            self.assertEqual([r["label"] for r in rows], [
                "default_time_f113", "boundary_f149", "cyclic_wrap_f125",
                "base_only_f137", "auto_blend_f11", "exception_f113",
                "after_exception_f113"])
            self.assertEqual([r["frame"] for r in rows], [113, 149, 125, 137, 11, 113, 113])
            normal = [r for r in rows if not r["inject"]]
            self.assertEqual(len(normal), 6)
            for row in normal:
                tag = row["label"]
                self.assertEqual(row["rc"], 0, (tag, row["raised"], row["stdout_tail"]))
                self.assertEqual(row["raised"], "", tag)
                self.assertTrue(row["report_exists"], tag)
                self.assertEqual(row["selected_arm"], "ComboArm", tag)
                self.assertEqual(row["verdict"], ["OK"], (tag, row["warnings"]))
                self.assertEqual(set(row["warnings"]), {"POSE_NOOP(1/6)", "WEIGHT_LEAK"}, tag)
                self.assertEqual(row["xtalk_rows"], 6, tag)
                self.assertTrue(row["unchanged"], (tag, row["diff"]))
                self.assertEqual(row["diff"], [], tag)
                self.assertTrue(row["scrub_equal"], (tag, row["scrub_diff"]))
                self.assertEqual(row["scrub_diff"], [], tag)
                for st in (row["state_after"], row["state_scrubbed"]):
                    self.assertTrue(st["equal"] and st["semantic_equal"]
                                    and st["pose_equal"], (tag, st))
                    self.assertEqual(st["semantic_diff"], [], tag)
                    self.assertEqual(st["pose_diff"], [], tag)
                    self.assertEqual(st["semantic_digest_before"],
                                     st["semantic_digest_after"], tag)
                    self.assertLessEqual(max(st["pose_max_abs"].values()), 1e-4, tag)
                self.assertEqual(row["state_after"]["semantic_digest_after"],
                                 row["state_scrubbed"]["semantic_digest_after"], tag)
            self.assertEqual(len({r["digest"] for r in normal}), 1)
            by_label = {r["label"]: r for r in rows}
            varying = ("default_time_f113", "boundary_f149", "cyclic_wrap_f125",
                       "base_only_f137", "auto_blend_f11")
            self.assertEqual(len({by_label[k]["pose_digest"] for k in varying}), 5)
            self.assertEqual(by_label["after_exception_f113"]["pose_digest"],
                             by_label["default_time_f113"]["pose_digest"])
            exc = by_label["exception_f113"]
            self.assertIsNone(exc["rc"])
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])
            self.assertIsNone(exc["digest"])
            self.assertEqual(exc["xtalk_rows"], 0)
            self.assertTrue(exc["unchanged"], exc["diff"])
            self.assertEqual(exc["diff"], [])
            self.assertTrue(exc["scrub_equal"], exc["scrub_diff"])
            self.assertEqual(exc["scrub_diff"], [])
            for st in (exc["state_after"], exc["state_scrubbed"]):
                self.assertTrue(st["equal"] and st["semantic_equal"] and st["pose_equal"], st)
                self.assertEqual(st["semantic_diff"], [])
                self.assertEqual(st["pose_diff"], [])

            self.assertTrue(res["final"]["equal"], res["final"]["diff"])
            self.assertEqual(res["final"]["diff"], [])
            self.assertTrue(res["final"]["state"]["equal"], res["final"]["state"])
            self.assertEqual(res["final"]["state_digest"], res["default_state_digest"])

            aa = res["auto_anim"]
            self.assertEqual([r["frame"] for r in aa["rows_influence"]], list(range(8, 14)))
            self.assertEqual([r["frame"] for r in aa["rows_one_side"]], list(range(8, 14)))
            self.assertEqual([r["frame"] for r in aa["rows_time"]], list(range(8, 14)))
            for r in aa["rows_influence"]:
                self.assertTrue(r["match"], r)
                self.assertEqual(r["diff"], [], r)
                self.assertTrue(r["curve_overrides_auto"], r)
                self.assertAlmostEqual(r["eff_low"], r["curve_low"], places=4)
                if r["eff_high"] is not None:
                    self.assertAlmostEqual(r["eff_high"], r["curve_high"], places=4)
                self.assertAlmostEqual(r["strip_infl_low"], r["curve_low"], places=4)
                self.assertAlmostEqual(r["strip_infl_high"], r["curve_high"], places=4)
            self.assertEqual(len({r["pose_digest"] for r in aa["rows_influence"]}), 6)

            for r in aa["rows_one_side"]:
                self.assertTrue(r["match"], r)
                self.assertEqual(r["diff"], [], r)
                self.assertAlmostEqual(r["eff_low"], 0.8, places=4)
                if r["eff_high"] is not None:
                    self.assertAlmostEqual(r["eff_high"], r["auto_ramp_high"], places=4)
                self.assertAlmostEqual(r["strip_infl_high"], r["high_curve_readback"],
                                       places=4)
            self.assertTrue(any(
                r["eff_high"] is not None
                and abs(r["eff_high"] - r["high_curve_readback"]) > 1e-3
                for r in aa["rows_one_side"]))

            time_rows = aa["rows_time"]
            self.assertEqual([r["mapped_low"] for r in time_rows],
                             [10.0, 11.0, 0.0, 1.0, 2.0, 3.0])
            self.assertEqual([r["mapped_high"] for r in time_rows],
                             [2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
            self.assertEqual([r["time_cycles"] for r in time_rows],
                             [False, False, True, True, True, True])
            for r in time_rows:
                self.assertTrue(r["match"], r)
                self.assertEqual(r["diff"], [], r)
                if r["eff_low"] is not None:
                    self.assertAlmostEqual(r["eff_low"], r["curve_low"], places=4)
                else:
                    self.assertIn(r["mapped_low"], (0.0, 1.0), r)
                if r["eff_high"] is not None:
                    self.assertAlmostEqual(r["eff_high"], r["curve_high"], places=4)
                self.assertAlmostEqual(r["strip_infl_low"], r["curve_low"], places=4)
                self.assertAlmostEqual(r["strip_infl_high"], r["curve_high"], places=4)
            self.assertEqual(len({r["pose_digest"] for r in time_rows}), 6)


if __name__ == "__main__":
    unittest.main()