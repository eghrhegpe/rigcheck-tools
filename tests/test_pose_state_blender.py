# -*- coding: utf-8 -*-
"""检测链姿态状态保护真实 Blender 回归。

验收场景：带四元数 Action 的真实夹具上，故意压阈值让 G6 / G6t 判 FAIL，
触发 G6 特写与 G6t 自动切面，再跑 G8；要求：
  - 所有骨骼 rotation_mode 执行前后完全一致（QUATERNION）；
  - 四元数 Action 逐帧姿态矩阵与通道读数前后一致，没有静默变零；
  - 检测结果不因是否执行切面截图而改变；
  - 重复执行判词一致；
  - 扫描途中抛异常、清姿态回调自身抛异常时仍恢复 rotation_mode。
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
PROBE = ROOT / "tests" / "pose_state_gate_probe.py"


class TestPoseStateBlenderGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_g6_failure_evidence_preserves_quaternion_actions_and_modes(self):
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
            self.assertIn("POSE_STATE_PROBE OK", log)

            res = json.loads((Path(td) / "probe_result.json").read_text(encoding="utf-8"))
            modes = res["modes_before"]
            self.assertTrue(modes)
            self.assertEqual(set(modes.values()), {"QUATERNION"}, modes)
            # 四元数 Action 确实在驱动骨骼（姿态矩阵逐帧变化，且旋转轴分量非零）
            self.assertGreater(res["snap_quat_axis_peak"], 0.05)

            runs = {x["tag"]: x for x in res["runs"]}
            for tag in ("r1", "r2", "r3"):
                x = runs[tag]
                self.assertTrue(x["modes_equal"], tag)
                self.assertTrue(x["snap_equal"], tag)
                self.assertTrue(x["pose_cleared"], tag)
                self.assertTrue(x["shot_exists"], tag)
                self.assertNotEqual(x["verdicts"]["gate"], "OK", tag)
                self.assertTrue(x["verdicts"]["g6"].startswith("FAIL"), (tag, x["verdicts"]))
                self.assertTrue(x["verdicts"]["g6_raw"].startswith("FAIL"), (tag, x["verdicts"]))
                self.assertTrue(x["verdicts"]["g6t"].startswith("FAIL"), (tag, x["verdicts"]))
                self.assertEqual(x["verdicts"]["g8"], "OK", tag)
                self.assertEqual(x["verdicts"]["clips"], ["walk_fixture"], tag)

            # 自动切面：默认打开时真实产出 PNG；--no-section 时不产出，但判词/G8 完全不变
            self.assertTrue(runs["r1"]["section_exists"], runs["r1"]["section"])
            self.assertTrue(runs["r2"]["section_exists"], runs["r2"]["section"])
            self.assertFalse(runs["r3"]["section"], runs["r3"]["section"])
            self.assertFalse(runs["r3"]["section_exists"])
            self.assertEqual(runs["r1"]["verdicts"], runs["r2"]["verdicts"])
            self.assertEqual(runs["r1"]["verdicts"], runs["r3"]["verdicts"])
            self.assertEqual(runs["r1"]["g8"], runs["r2"]["g8"])
            self.assertEqual(runs["r1"]["g8"], runs["r3"]["g8"])

            exc = res["exc"]
            self.assertTrue(exc["body_raised"])
            self.assertTrue(exc["body_modes_equal"])
            self.assertTrue(exc["body_pose_cleared"])
            self.assertTrue(exc["clear_raised"])
            self.assertTrue(exc["clear_modes_equal"])
            self.assertTrue(exc["section_raised"])
            self.assertTrue(exc["section_modes_equal"])
            self.assertTrue(exc["section_pose_cleared"])
            self.assertTrue(exc["closeup_raised"])
            self.assertTrue(exc["closeup_modes_equal"])
            self.assertTrue(exc["closeup_pose_cleared"])
            self.assertTrue(exc["audit_raised"])
            self.assertTrue(exc["audit_modes_equal"])
            self.assertTrue(res["final_snap_equal"])
            self.assertTrue(res["final_modes_equal"])


if __name__ == "__main__":
    unittest.main()
