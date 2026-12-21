# -*- coding: utf-8 -*-
"""多 Track NLA + Strip(blend/repeat/scale) 组合的真实 Blender 审计隔离回归。

使用独立夹具 NlaArm（非 Rigify、全 XYZ）：
- 直接 Action(nla_active) + 3 条 NLA Track（base REPLACE / add ADD / time REPLACE）；
- 验证多 Track 同时参与求值、ADD 重叠骨逐通道加法、REPLACE 覆盖、repeat/scale 时间映射；
- 在默认组合、周期边界帧、REPLACE、仅 NLA、缩放中帧分别运行 bind_audit，
  比较审计前后完整快照（姿态/矩阵/全部 Action 与 Strip 参数/帧/活动对象），
  并在审计后跨帧回刷确认动画语义未损坏；覆盖异常注入与异常后重跑。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_nla_matrix_fixture.py"
PROBE = ROOT / "tests" / "nla_matrix_probe.py"

STRIP_KEYS = ("blend_type", "repeat", "scale", "frame_start", "frame_end",
              "action_frame_start", "action_frame_end", "influence",
              "use_animated_time", "mute")


class TestNlaMatrixBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_multi_track_nla_strip_params_and_audit_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "nla_matrix.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-3000:])
            self.assertIn("armatures=1 meshes=7 bones=18 actions=4 nla_tracks=3",
                          gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=360, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("NLA_MATRIX_PROBE OK", log)

            res = json.loads((Path(td) / "nla_matrix_result.json").read_text(encoding="utf-8"))

            anim = res["default_anim"]
            self.assertEqual((anim["action"], anim["action_slot"], anim["use_nla"]),
                             ("nla_active", "OBNlaArm", True))
            tracks = anim["tracks"]
            self.assertEqual([t["name"] for t in tracks],
                             ["base_track", "add_track", "time_track"])
            self.assertTrue(all(t["mute"] is False for t in tracks))
            strips = {t["name"]: t["strips"][0] for t in tracks}
            self.assertEqual(
                tuple(strips["base_track"][k] for k in STRIP_KEYS),
                ("REPLACE", 1.0, 1.0, 1.0, 25.0, 1.0, 25.0, 1.0, False, False))
            self.assertEqual(
                tuple(strips["add_track"][k] for k in STRIP_KEYS),
                ("ADD", 1.0, 1.0, 1.0, 25.0, 1.0, 25.0, 1.0, False, False))
            self.assertEqual(
                tuple(strips["time_track"][k] for k in STRIP_KEYS),
                ("REPLACE", 2.0, 2.0, 1.0, 33.0, 1.0, 9.0, 1.0, False, False))
            self.assertEqual(
                [s["action"] for s in strips.values()],
                ["nla_base", "nla_add", "nla_time"])

            semantic = res["semantic"]
            for name, row in semantic["layers"].items():
                self.assertTrue(row["match"], (name, row["diff"]))
                self.assertEqual(row["diff"], [], name)
            for name, val in semantic["sources_nonzero"].items():
                self.assertTrue(val, name)
            for name in ("overlap_equals_add_only", "base_only_kept",
                         "time_kept", "active_kept", "replace_differs_from_add"):
                row = semantic["replace_blend"][name]
                self.assertTrue(row["match"], (name, row["diff"]))
                self.assertEqual(row["diff"], [], name)
            self.assertTrue(semantic["add_replace_roundtrip"]["equal"],
                            semantic["add_replace_roundtrip"]["diff"])
            self.assertEqual(semantic["add_replace_roundtrip"]["diff"], [])

            tm = res["time_matrix"]
            self.assertEqual([(row["scene_frame"], row["action_frame"])
                              for row in tm["rows"]],
                             [(1, 1), (5, 3), (9, 5), (17, 1), (21, 3), (25, 5), (33, 9)])
            for row in tm["rows"]:
                self.assertTrue(row["match"], (row, row["diff"]))
                self.assertEqual(row["diff"], [], row)
            for name in ("repeat_cycle_mid_equal", "repeat_cycle_end_equal",
                         "not_constant_across_time"):
                self.assertTrue(tm["cycle"][name], name)
            scale1 = tm["scale_one_at_f5"]
            self.assertTrue(scale1["matches_direct_action_f5"], scale1["diff"])
            self.assertEqual(scale1["diff"], [])
            self.assertTrue(scale1["differs_from_default_scale2_f5"], scale1["effect_diff"])
            repeat1 = tm["repeat_one_at_f17"]
            self.assertTrue(repeat1["matches_direct_action_f9"], repeat1["diff"])
            self.assertEqual(repeat1["diff"], [])
            self.assertTrue(repeat1["differs_from_default_repeat2_f17"], repeat1["effect_diff"])

            rows = res["audit_rows"]
            self.assertEqual([r["label"] for r in rows],
                             ["default_add_f9", "repeat_boundary_f17", "blend_replace_f9",
                              "nla_only_f9", "time_scaled_f5", "exception_add_f9",
                              "after_exception_f9"])
            normal = [r for r in rows if not r["inject"]]
            self.assertEqual(len(normal), 6)
            for row in normal:
                tag = row["label"]
                self.assertEqual(row["rc"], 0, (tag, row["raised"], row["stdout_tail"]))
                self.assertEqual(row["raised"], "", tag)
                self.assertTrue(row["report_exists"], tag)
                self.assertEqual(row["selected_arm"], "NlaArm", tag)
                self.assertEqual(row["verdict"], ["OK"], (tag, row["warnings"]))
                self.assertEqual(row["xtalk_rows"], 6, tag)
                self.assertTrue(row["unchanged"], (tag, row["diff"]))
                self.assertEqual(row["diff"], [], tag)
                self.assertTrue(row["scrub_equal"], (tag, row["scrub_diff"]))
                self.assertEqual(row["scrub_diff"], [], tag)
            digests = {r["digest"] for r in normal}
            self.assertEqual(len(digests), 1, digests)

            by_label = {r["label"]: r for r in rows}
            varying = ("default_add_f9", "repeat_boundary_f17", "blend_replace_f9",
                       "nla_only_f9", "time_scaled_f5")
            pose_digests = {by_label[k]["pose_digest"] for k in varying}
            self.assertEqual(len(pose_digests), len(varying), pose_digests)
            self.assertEqual(by_label["after_exception_f9"]["pose_digest"],
                             by_label["default_add_f9"]["pose_digest"])

            exc = by_label["exception_add_f9"]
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