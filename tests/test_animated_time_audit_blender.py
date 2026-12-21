# -*- coding: utf-8 -*-
"""Animated Strip Time 非线性时间映射与绑定审计隔离的真实 Blender 回归。

独立夹具 AstArm 用 active Action 的 F-Curve 驱动 NLA Strip 的 strip_time：
场景 101/107/.../149 -> Action 帧 1/2/3/6/9/15/21/23/25（非均匀步长）。
验证：
- 每帧 strip_time 属性与完整骨架姿态等于对应 Action 帧的直接 Action 求值；
- 与线性映射/关闭 Animated Strip Time 不同，驱动 F-Curve 路径/键值/插值正确；
- 4 个不同时间点的 bind_audit 隔离 + 异常注入/重跑，进入/退出完整状态与跨帧回刷一致；
- core.anim_action_eval 的 plan/iter/context 能保留驱动 Action 并按真实曲线采样。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_animated_time_fixture.py"
PROBE = ROOT / "tests" / "animated_time_audit_probe.py"

STRIP_KEYS = ("action", "action_slot", "mute", "frame_start", "frame_end",
              "action_frame_start", "action_frame_end", "scale", "repeat",
              "blend_type", "extrapolation", "influence", "use_animated_time",
              "use_animated_time_cyclic")


class TestAnimatedTimeAuditBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_animated_strip_time_nonlinear_mapping_and_audit_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "animated_time.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-3000:])
            self.assertIn("armatures=1 meshes=7 bones=18 actions=2 nla_tracks=1 "
                          "animated_strip_time=True strip_span=101:149", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=360, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("ANIMATED_TIME_PROBE OK", log)

            res = json.loads((Path(td) / "animated_time_result.json").read_text(encoding="utf-8"))

            anim = res["default_anim"]
            self.assertEqual((anim["action"], anim["action_slot"], anim["use_nla"]),
                             ("ast_driver", "OBAstArm", True))
            self.assertEqual(len(anim["tracks"]), 1)
            track = anim["tracks"][0]
            self.assertEqual((track["name"], track["mute"]), ("ast_time_track", False))
            self.assertEqual(len(track["strips"]), 1)
            strip = track["strips"][0]
            self.assertEqual(
                tuple(strip[k] for k in STRIP_KEYS),
                ("ast_walk", "OBAstArm", False, 101.0, 149.0, 1.0, 25.0,
                 1.0, 1.0, "REPLACE", "HOLD", 1.0, True, False))
            self.assertEqual(len(anim["active_fcurves"]), 1)

            rows = res["mapping_rows"]
            self.assertEqual([(x["scene_frame"], x["action_frame"]) for x in rows],
                             [(101, 1), (107, 2), (113, 3), (119, 6), (125, 9),
                              (131, 15), (137, 21), (143, 23), (149, 25)])
            for row in rows:
                tag = row["scene_frame"]
                self.assertTrue(row["strip_time_match"], row)
                self.assertAlmostEqual(row["observed_strip_time"],
                                       float(row["action_frame"]), places=3)
                self.assertTrue(row["pose_match"], (tag, row["diff"]))
                self.assertEqual(row["diff"], [], tag)
            self.assertEqual(len({x["pose_digest"] for x in rows}), len(rows))

            nl = res["nonlinear"]
            self.assertEqual(nl["strip_time_deltas_per_6_scene_frames"],
                             [1, 1, 3, 3, 6, 6, 2, 2])
            self.assertTrue(nl["deltas_non_uniform"], nl)
            self.assertAlmostEqual(nl["linear_expected_action_at_107"], 4.0, places=3)
            self.assertTrue(nl["matches_direct_action2"], nl)
            self.assertTrue(nl["differs_from_linear_action4"], nl["differs_from_linear_fields"])
            self.assertTrue(nl["no_animated_time_differs"], nl["no_animated_time_diff_fields"])
            self.assertTrue(nl["driver_fcurve_ok"], nl["driver_fcurve_signature"])
            sig = nl["driver_fcurve_signature"]
            self.assertEqual(len(sig), 1)
            self.assertEqual(sig[0]["data_path"],
                             'animation_data.nla_tracks["ast_time_track"]'
                             '.strips["ast_time_strip"].strip_time')
            self.assertEqual(sig[0]["slot"], "OBAstArm")
            self.assertEqual([(k[0], k[1], k[2]) for k in sig[0]["keys"]],
                             [(101.0, 1.0, "LINEAR"), (113.0, 3.0, "LINEAR"),
                              (125.0, 9.0, "LINEAR"), (137.0, 21.0, "LINEAR"),
                              (149.0, 25.0, "LINEAR")])

            aae = res["aae_probe"]
            self.assertTrue(aae["ok"], (aae.get("error"), aae.get("trace")))
            self.assertEqual(aae["domain"], "nla_animated_scene")
            self.assertEqual(aae["window"],
                             {"scene_frames": [101, 113, 125, 137, 149],
                              "action_frames": [None, None, None, None, None],
                              "domain": "nla_animated_scene"})
            self.assertEqual(aae["plan_frames_action_frame"], [None] * 5)
            self.assertEqual(aae["active_during"], "ast_driver")
            self.assertTrue(aae["bound"].get("animated_time_driver_kept"), aae["bound"])
            self.assertEqual((aae["bound"]["in_nla"], aae["bound"]["track"],
                              aae["bound"]["strip"], aae["bound"]["skip"]),
                             (True, "ast_time_track", "ast_time_strip", False))
            self.assertGreaterEqual(aae["timing"].get("strip_time", 0.0), 1.0)
            self.assertTrue(aae["restore_equal"], aae["restore_diff"])
            self.assertEqual(aae["restore_diff"], [])
            self.assertEqual([(s["scene_frame"], s["expected_action_frame"])
                              for s in aae["samples"]],
                             [(101, 1), (113, 3), (125, 9), (137, 21), (149, 25)])
            for s in aae["samples"]:
                self.assertIsNone(s["action_frame"], s)
                self.assertAlmostEqual(s["observed_strip_time"],
                                       float(s["expected_action_frame"]), places=3)
                self.assertTrue(s["pose_match"], (s["scene_frame"], s["diff"]))
                self.assertEqual(s["diff"], [], s["scene_frame"])

            arows = res["audit_rows"]
            self.assertEqual([a["label"] for a in arows],
                             ["animated_f101", "animated_f119", "animated_f131",
                              "animated_f149", "exception_f131",
                              "after_exception_f131"])
            normal = [a for a in arows if not a["inject"]]
            self.assertEqual(len(normal), 5)
            for a in normal:
                tag = a["label"]
                self.assertEqual(a["rc"], 0, (tag, a["raised"], a["stdout_tail"]))
                self.assertEqual(a["raised"], "", tag)
                self.assertTrue(a["report_exists"], tag)
                self.assertEqual(a["selected_arm"], "AstArm", tag)
                self.assertEqual(a["verdict"], ["OK"], (tag, a["warnings"]))
                self.assertEqual(a["xtalk_rows"], 6, tag)
                self.assertTrue(a["unchanged"], (tag, a["diff"]))
                self.assertEqual(a["diff"], [], tag)
                self.assertTrue(a["scrub_equal"], (tag, a["scrub_diff"]))
                self.assertEqual(a["scrub_diff"], [], tag)
            self.assertEqual(len({a["digest"] for a in normal}), 1)
            by_label = {a["label"]: a for a in arows}
            digit_frames = ("animated_f101", "animated_f119",
                            "animated_f131", "animated_f149")
            self.assertEqual(len({by_label[k]["pose_digest"] for k in digit_frames}), 4)
            self.assertEqual(by_label["after_exception_f131"]["pose_digest"],
                             by_label["animated_f131"]["pose_digest"])

            exc = by_label["exception_f131"]
            self.assertIsNone(exc["rc"])
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])
            self.assertIsNone(exc["digest"])
            self.assertTrue(exc["unchanged"], exc["diff"])
            self.assertEqual(exc["diff"], [])
            self.assertTrue(exc["scrub_equal"], exc["scrub_diff"])
            self.assertEqual(exc["scrub_diff"], [])

            self.assertTrue(res["final_matches_default"], res["final_diff"])
            self.assertEqual(res["final_diff"], [])


if __name__ == "__main__":
    unittest.main()