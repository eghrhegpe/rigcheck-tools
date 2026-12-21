# -*- coding: utf-8 -*-
"""bind_audit + pose_sweep 完整姿态事务真实 Blender 回归。

基线是非默认手动姿态（混合 QUATERNION/XYZ、平移/旋转、约束一启用一静音、IK_FK 非 0），
要求 bind_audit 连续两次、pose_sweep.sweep / sweep_union / tear_marks / main(--tpose)
以及中途异常退出后，matrix_basis、rotation_mode、约束 mute、IK_FK、逐骨世界矩阵
全部恢复到进入前状态，而不是统一清零。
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

MAKE_PASS = ROOT / "fixtures" / "make_bind_flow_pass_fixture.py"
PROBE = ROOT / "tests" / "pose_transaction_probe.py"


class TestPoseTransactionBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_bind_audit_and_pose_sweep_restore_original_pose_transform(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "pass.blend")
            gen = subprocess.run(
                [self.exe, "-b", "--factory-startup", "--python-exit-code", "1",
                 "-P", str(MAKE_PASS), "--", "--out", src],
                capture_output=True, text=True, timeout=120, cwd=str(ROOT))
            self.assertEqual(gen.returncode, 0, (gen.stdout + gen.stderr)[-3000:])

            r = subprocess.run(
                [self.exe, "-b", src, "--python-exit-code", "1",
                 "-P", str(PROBE), "--", "--root", str(ROOT), "--work", td],
                capture_output=True, text=True, timeout=300, cwd=str(ROOT))
            log = (r.stdout or "") + "\n" + (r.stderr or "")
            self.assertEqual(r.returncode, 0, log[-5000:])
            self.assertNotIn("Traceback", log)
            self.assertIn("POSE_TRANSACTION_PROBE OK", log)

            res = json.loads((Path(td) / "pose_transaction_result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["baseline_modes"]["DEF-upper_arm.L"], "QUATERNION")
            self.assertEqual(res["baseline_modes"]["DEF-spine.003"], "XYZ")
            self.assertEqual(res["baseline_constraints"],
                             [["TX_ACTIVE", False], ["TX_MUTED", True]])
            self.assertEqual(res["baseline_ik_fk"],
                             {"DEF-upper_arm.L": 0.25, "DEF-thigh.L": 0.75})
            self.assertEqual(res["baseline_non_identity_bones"],
                             ["DEF-spine.003", "DEF-thigh.L", "DEF-upper_arm.L"])
            self.assertTrue(res["final_equal"])
            self.assertTrue(res["sweep_json_exists"])

            checks = {x["name"]: x for x in res["checks"]}
            for name, x in checks.items():
                self.assertTrue(x["pose_equal"], (name, x["diff_keys"], x["snapshot"]))
                if name == "sweep_exception":
                    self.assertTrue(x["raised"].startswith("RuntimeError:"), x["raised"])
                else:
                    self.assertEqual(x["raised"], "", (name, x["raised"]))
            # 异常后仍能继续扫描并恢复
            self.assertGreaterEqual(checks["sweep_after_exception"]["result"], 1)


if __name__ == "__main__":
    unittest.main()
