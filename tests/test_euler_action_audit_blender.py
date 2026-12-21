# -*- coding: utf-8 -*-
"""非 Rigify 欧拉 Action + NLA 混合的真实 Blender 审计隔离回归。

EulerArm 全部 XYZ 骨、纯欧拉 Action（euler_direct）与未静音 NLA Track（euler_nla）分骨混合；
MixedArm 预置混合 QUATERNION/XYZ 姿态，用来与纯欧拉骨架交替审计。每步检查完整姿态
（mode / matrix_basis / 约束 / IK_FK / 逐骨世界矩阵）、Action/slot/use_nla/NLA track+strip
状态、场景帧与活动对象不变，并比较连续审计/切换 Action/异常后审计的判词与读数摘要。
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

MAKE_EULER = ROOT / "fixtures" / "make_euler_action_fixture.py"
PROBE = ROOT / "tests" / "euler_action_audit_probe.py"


class TestEulerActionAuditBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_non_rigify_euler_action_nla_and_mixed_mode_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "euler_action.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_EULER), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-3000:])
            self.assertIn("armatures=2 meshes=14 bones=18 euler_actions=3 nla_tracks=1",
                          gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=360, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("EULER_ACTION_PROBE OK", log)

            res = json.loads((Path(td) / "euler_action_result.json").read_text(encoding="utf-8"))
            self.assertTrue(res["euler_all_xyz_baseline"], res.get("euler_modes_baseline"))
            self.assertEqual(res["mixed_modes_baseline"],
                             {"DEF-upper_arm.L": "QUATERNION",
                              "DEF-spine.003": "XYZ",
                              "DEF-thigh.L": "QUATERNION"})
            self.assertEqual(res["mixed_constraints"],
                             [["M_ACTIVE", False], ["M_MUTED", True]])
            self.assertEqual(res["mixed_ik_fk"],
                             {"DEF-upper_arm.L": 0.35, "DEF-thigh.L": 0.8})
            self.assertTrue(res["mixed_no_animation_data"], res.get("mixed_anim_baseline"))

            anim = res["euler_direct_anim"]
            self.assertEqual(anim["action"], "euler_direct")
            self.assertEqual(anim["action_slot"], "OBEulerArm")
            self.assertTrue(anim["use_nla"])
            self.assertEqual(len(anim["tracks"]), 1)
            track = anim["tracks"][0]
            self.assertEqual((track["name"], track["mute"]),
                             ("euler_nla_track", False))
            self.assertEqual(len(track["strips"]), 1)
            strip = track["strips"][0]
            self.assertEqual((strip["action"], strip["action_slot"], strip["mute"]),
                             ("euler_nla", "OBEulerArm", False))
            self.assertEqual((strip["frame_start"], strip["frame_end"],
                              strip["action_frame_start"], strip["action_frame_end"]),
                             (1.0, 25.0, 1.0, 25.0))
            self.assertEqual((strip["scale"], strip["repeat"], strip["blend_type"],
                              strip["extrapolation"], strip["use_reverse"], strip["influence"]),
                             (1.0, 1.0, "REPLACE", "HOLD", False, 1.0))

            self.assertTrue(res["action_switch_back_equal"], res.get("action_switch_back_diff"))
            self.assertEqual(res["baseline_alt_anim"]["action"], "euler_alt")
            self.assertTrue(res["baseline_alt_anim"]["use_nla"])
            self.assertEqual(res["baseline_alt_anim"]["tracks"][0]["mute"], False)
            self.assertIsNone(res["baseline_nla_only_anim"]["action"])
            self.assertIsNone(res["baseline_nla_only_anim"]["action_slot"])
            self.assertTrue(res["baseline_nla_only_anim"]["use_nla"])
            self.assertEqual(res["baseline_nla_only_anim"]["tracks"][0]["mute"], False)

            self.assertTrue(res["nla_effect"]["muted_world_differs"], res["nla_effect"])
            self.assertTrue(res["nla_effect"]["nla_only_non_rest"], res["nla_effect"])
            self.assertEqual(res["nla_effect"]["strip_influence"], 1.0)
            self.assertTrue(res["final_matches_direct_back"], res.get("final_diff"))

            checks = res["checks"]
            self.assertEqual(len(checks), 10)
            for c in checks:
                tag = c["label"]
                self.assertTrue(c["unchanged"], (tag, c["diff"]))
                self.assertEqual(c["diff"], [], tag)
            normal = [c for c in checks if c["label"] != "exception_euler"]
            self.assertEqual(len(normal), 9)
            for c in normal:
                tag = c["label"]
                self.assertEqual(c["raised"], "", (tag, c["raised"]))
                self.assertEqual(c["rc"], 0, (tag, c["stdout_tail"]))
                self.assertTrue(c["report_exists"], tag)
                self.assertEqual(c["selected_arm"], c["want_arm"], tag)
                self.assertEqual(c["verdict"], ["OK"], (tag, c["verdict"], c["warnings"]))
                self.assertEqual(c["xtalk_rows"], 6, tag)
            # 连续两次、切换 Action、混合模式交替、异常后重跑：读数摘要必须一致
            euler_digests = {c["digest"] for c in normal if c["want_arm"] == "EulerArm"}
            self.assertEqual(len(euler_digests), 1, euler_digests)

            exc = next(c for c in checks if c["label"] == "exception_euler")
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])


if __name__ == "__main__":
    unittest.main()