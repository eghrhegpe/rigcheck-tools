# -*- coding: utf-8 -*-
"""真实 Rigify RIG + Metarig 混合资产审计隔离的真实 Blender 回归。

用 Blender 5.2 内置 Rigify 真正生成 human metarig + RIG（不是手写伪 Rigify 命名）：
  - `--arm RIG-Metarig`：真实控制骨姿态表 + 约束图驱动 DEF 骨，active Action 恢复；
  - `--arm Metarig`：同一姿态表经 fallback 解析到无 DEF- 前缀的 metarig 骨名，6 项全测；
  - RIG → Metarig → RIG 交替、两套骨架异常注入、跨帧回刷与完整状态/摘要对照。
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

MAKE_FIXTURE = ROOT / "fixtures" / "make_rigify_mixed_fixture.py"
PROBE = ROOT / "tests" / "rigify_mixed_probe.py"
TESTS = ["f_pinky.03.R", "hand_fk.R", "upper_arm_fk.R",
         "spine_fk.002", "neck", "thigh_fk.L"]
META_RESOLVE = {
    "f_pinky.03.R": "f_pinky.03.R",
    "hand_fk.R": "hand.R",
    "upper_arm_fk.R": "upper_arm.R",
    "spine_fk.002": "spine.003",
    "neck": "spine.006",
    "thigh_fk.L": "thigh.L",
}


class TestRigifyMixedBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_real_rigify_and_metarig_mixed_audit_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "rigify_mixed.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_FIXTURE), "--", "--out", src],
                capture_output=True, text=True, timeout=180, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-4000:])
            self.assertIn("armatures=2 asset_meshes=16 bones_rig=706 bones_meta=159 "
                          "actions=1 widget_collections=1 ui_texts=1", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=600, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("RIGIFY_MIXED_PROBE OK", log)

            res = json.loads((Path(td) / "rigify_mixed_result.json").read_text(encoding="utf-8"))
            info = res["info"]
            self.assertEqual(info["armatures"], ["Metarig", "RIG-Metarig"])
            self.assertEqual(info["bones"], {"RIG-Metarig": 706, "Metarig": 159})
            for name in ("RIG-Metarig", "Metarig"):
                self.assertEqual(len(info["meshes"][name]), 8, name)
            self.assertFalse(set(info["meshes"]["RIG-Metarig"]) & set(info["meshes"]["Metarig"]))
            self.assertIn("finger_R", info["meshes"]["RIG-Metarig"])
            self.assertIn("finger_R_M", info["meshes"]["Metarig"])
            self.assertIn("QUATERNION", info["rig_modes"])
            self.assertGreaterEqual(len(info["rig_modes"]), 3)
            self.assertGreaterEqual(info["rig_constraint_bones"], 300)
            self.assertEqual(sorted(info["rig_ik_fk"].keys()),
                             ["thigh_parent.L", "thigh_parent.R",
                              "upper_arm_parent.L", "upper_arm_parent.R"])
            self.assertTrue(all(abs(v) < 1e-6 for v in info["rig_ik_fk"].values()))
            self.assertEqual(info["rig_active_action"], "rigify_wave")
            self.assertEqual(info["rig_active_slot"], "OBRIG-Metarig")
            self.assertEqual(len(set(info["rig_fcurve_paths"])), 4)
            self.assertEqual(info["meta_active_action"], None)
            self.assertGreater(info["rig_non_identity_bones"], 0)
            self.assertGreaterEqual(info["meta_non_identity_bones"], 2)
            self.assertGreater(len(info["widget_objects"]), 0)
            self.assertEqual(info["widget_collections"], ["WGTS_Metarig"])
            self.assertEqual(info["ui_texts"], ["RIG-Metarig_ui.py"])
            self.assertEqual(info["baseline_frame"], [9, 0.0])

            self.assertEqual(info["resolve_rig"], {b: b for b in TESTS})
            self.assertEqual(info["resolve_meta"], META_RESOLVE)

            calls = {c["label"]: c for c in res["calls"]}
            self.assertEqual(list(calls), ["rig_1", "meta_1", "rig_exception", "rig_2",
                                           "meta_exception", "meta_2", "rig_3", "meta_3"])
            normal = [c for c in res["calls"] if not c["inject"]]
            self.assertEqual(len(normal), 6)
            for c in normal:
                tag = c["label"]
                want = c["want_arm"]
                other = "Metarig" if want == "RIG-Metarig" else "RIG-Metarig"
                self.assertEqual(c["rc"], 0, (tag, c["raised"], c["stdout_tail"]))
                self.assertEqual(c["raised"], "", tag)
                self.assertTrue(c["report_exists"], tag)
                self.assertEqual(c["selected_arm"], want, tag)
                self.assertEqual(c["other_armatures"], [other], tag)
                self.assertEqual(len(c["other_meshes"]), 8, tag)
                self.assertEqual(c["verdict"], ["OK"], (tag, c["verdict"], c["warnings"]))
                self.assertNotIn("POSE_NOOP", c["warnings"] or [], tag)
                self.assertEqual(c["pose_noop"], [], tag)
                self.assertEqual(c["xtalk_bones"], TESTS, tag)
                self.assertEqual(c["xtalk_rows"], 6, tag)
                self.assertGreater(c["xtalk_max_mm"], 10.0, tag)
                self.assertEqual(c["stretch_rows"], 6, tag)
                self.assertGreaterEqual(c["stretch_move_min"], 0.5, (tag, c["stretch_labels"]))
                self.assertFalse(c["skipped_stdout"], (tag, c["stdout_tail"]))
                self.assertEqual(c["weights_lt_090"], 0.0, tag)
                for arm in ("RIG-Metarig", "Metarig"):
                    st = c["state"][arm]
                    self.assertTrue(st["pre_equal"], (tag, arm, st["pre_diff"]))
                    self.assertTrue(st["equal"], (tag, arm, st["diff"]))
                    self.assertTrue(st["scrub_equal"], (tag, arm, st["scrub_diff"]))

            rig_digests = {c["digest"] for c in normal if c["want_arm"] == "RIG-Metarig"}
            meta_digests = {c["digest"] for c in normal if c["want_arm"] == "Metarig"}
            self.assertEqual(len(rig_digests), 1, rig_digests)
            self.assertEqual(len(meta_digests), 1, meta_digests)
            self.assertTrue(next(iter(rig_digests)))
            self.assertTrue(next(iter(meta_digests)))

            for label, want in (("rig_exception", "RIG-Metarig"),
                                ("meta_exception", "Metarig")):
                c = calls[label]
                self.assertIsNone(c["rc"], label)
                self.assertTrue(c["raised"].startswith("RuntimeError:"), (label, c["raised"]))
                self.assertFalse(c["report_exists"], label)
                self.assertIsNone(c["digest"], label)
                for arm in ("RIG-Metarig", "Metarig"):
                    st = c["state"][arm]
                    self.assertTrue(st["pre_equal"], (label, arm, st["pre_diff"]))
                    self.assertTrue(st["equal"], (label, arm, st["diff"]))
                    self.assertTrue(st["scrub_equal"], (label, arm, st["scrub_diff"]))

            for arm in ("RIG-Metarig", "Metarig"):
                self.assertTrue(res["final"][arm]["equal"], (arm, res["final"][arm]["diff"]))
                # 世界矩阵经重新求值后存在 1e-5 级浮点抖动（snapshot_diff 容差 1e-4），
                # 状态恢复以 snapshot_diff 为准；digest 仅作诊断字段输出，不做精确相等断言。
                self.assertTrue(res["final_digest"][arm])


if __name__ == "__main__":
    unittest.main()