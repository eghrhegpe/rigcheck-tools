# -*- coding: utf-8 -*-
"""多骨架 A→B→A 连续审计的真实 Blender 隔离回归。

两套骨名相同的 Armature（ArmA/ArmB）各有非默认但不同的姿态：混合 QUATERNION/XYZ、
平移/旋转、约束一启用一静音（且两套静音相反）、非零 IK_FK。用 bind_audit --arm 显式选中，
连续三轮 A→B→A，再注入 B 审计中途异常；每步之后两套骨架的 mode / matrix_basis /
约束 mute / IK_FK / 逐骨世界矩阵都必须分别等于各自基线，活动对象与场景上下文不变。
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

MAKE_MULTI = ROOT / "fixtures" / "make_multi_arm_audit_fixture.py"
PROBE = ROOT / "tests" / "multi_arm_audit_probe.py"


class TestMultiArmAuditBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_a_b_a_multi_armature_audit_keeps_independent_pose_state(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "multi_arm.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_MULTI), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            gen_log = (gen.stdout or "") + "\n" + (gen.stderr or "")
            self.assertEqual(gen.returncode, 0, gen_log[-3000:])
            self.assertIn("armatures=2 meshes=14 bones=18", gen.stdout)

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=420, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("MULTI_ARM_PROBE OK", log)

            res = json.loads((Path(td) / "multi_arm_result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["armatures"], ["ArmA", "ArmB"])
            self.assertEqual(len(res["meshes_a"]), 7)
            self.assertEqual(len(res["meshes_b"]), 7)
            self.assertFalse(set(res["meshes_a"]) & set(res["meshes_b"]))
            self.assertTrue(res["baseline_world_differs"])
            self.assertTrue(res["snapshot_arm_bound"])
            self.assertTrue(res["depsgraph_a_world_stable_while_b_posed"])
            self.assertTrue(res["depsgraph_b_restored"])

            # 两套骨架同骨名、但旋转模式/约束/IK_FK 分别保持各自基线
            self.assertEqual(res["baseline_modes_a"]["DEF-upper_arm.L"], "QUATERNION")
            self.assertEqual(res["baseline_modes_a"]["DEF-spine.003"], "XYZ")
            self.assertEqual(res["baseline_modes_b"]["DEF-upper_arm.L"], "XYZ")
            self.assertEqual(res["baseline_modes_b"]["DEF-spine.003"], "QUATERNION")
            self.assertEqual(res["baseline_constraints_a"],
                             [["A_ACTIVE", False], ["A_MUTED", True]])
            self.assertEqual(res["baseline_constraints_b"],
                             [["B_ON", True], ["B_OFF", False]])
            self.assertEqual(res["baseline_ik_fk_a"],
                             {"DEF-upper_arm.L": 0.25, "DEF-thigh.L": 0.75})
            self.assertEqual(res["baseline_ik_fk_b"],
                             {"DEF-upper_arm.L": 0.6, "DEF-thigh.L": 0.1})
            self.assertEqual(res["baseline_non_identity_a"],
                             ["DEF-spine.003", "DEF-thigh.L", "DEF-upper_arm.L"])
            self.assertEqual(res["baseline_non_identity_b"],
                             ["DEF-spine.003", "DEF-thigh.L", "DEF-upper_arm.L"])
            self.assertTrue(res["final_equal_a"])
            self.assertTrue(res["final_equal_b"])

            checks = res["checks"]
            self.assertEqual(len(checks), 12)
            normal = [c for c in checks if c["label"] != "exception_B"]
            self.assertEqual(len(normal), 11)
            for c in normal:
                tag = c["label"]
                self.assertEqual(c["raised"], "", (tag, c["raised"]))
                self.assertEqual(c["rc"], 0, (tag, c["stdout_tail"]))
                self.assertTrue(c["report_exists"], tag)
                self.assertEqual(c["selected_arm"], c["want_arm"], tag)
                other = "ArmB" if c["want_arm"] == "ArmA" else "ArmA"
                self.assertEqual(c["other_armatures"], [other], tag)
                self.assertEqual(c["verdict"], ["OK"], (tag, c["verdict"], c["warnings"]))
                self.assertNotIn("OTHER_ARMATURE", c["verdict"], tag)
                self.assertEqual(c["xtalk_rows"], 6, tag)
                self.assertTrue(c["A_equal"], (tag, c["A_diff"], c["A_snapshot"]))
                self.assertTrue(c["B_equal"], (tag, c["B_diff"], c["B_snapshot"]))
                self.assertEqual(c["active_after"], c["active_before"], tag)
                self.assertEqual(c["scene_after"], c["scene_before"], tag)

            exc = next(c for c in checks if c["label"] == "exception_B")
            self.assertTrue(exc["raised"].startswith("RuntimeError:"), exc["raised"])
            self.assertFalse(exc["report_exists"])
            self.assertTrue(exc["A_equal"], (exc["A_diff"], exc["A_snapshot"]))
            self.assertTrue(exc["B_equal"], (exc["B_diff"], exc["B_snapshot"]))
            self.assertEqual(exc["active_after"], exc["active_before"])
            self.assertEqual(exc["scene_after"], exc["scene_before"])


if __name__ == "__main__":
    unittest.main()