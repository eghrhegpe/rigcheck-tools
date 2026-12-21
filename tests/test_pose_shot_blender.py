# -*- coding: utf-8 -*-
"""core.pose_shot 完整姿态/场景状态事务真实 Blender 回归。

在带四元数 Action 的 PassRig 夹具上，故意设置非默认引擎/分辨率/相机/着色/对象颜色与
hide_render/约束静音/IK_FK，运行会切 XYZ、切 FK、隔离隐藏、画热力顶点色、出图例、
改引擎和相机的 pose_shot，验证正常、异常和重复执行后：
  - rotation_mode、matrix_basis、约束 mute、IK_FK 完全恢复；
  - 渲染设置、相机、着色、对象颜色/hide_render、heat 顶点色属性完全恢复；
  - 四元数 Action 逐帧读数不变；
  - 临时对象/相机/字体/材质/图片无泄漏，输出图集与热力图 JSON 真实产出。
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
PROBE = ROOT / "tests" / "pose_shot_state_probe.py"


class TestPoseShotStateBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            strict = os.environ.get("RIGCHECK_REQUIRE_BLENDER") == "1" or "RIGCHECK_BLENDER" in os.environ
            if strict:
                raise RuntimeError("必须运行真实 Blender，但找不到可执行文件（禁止跳过）")
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")

    def test_pose_shot_restores_scene_pose_and_cleans_temp_data(self):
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
            self.assertIn("POSE_SHOT_PROBE OK", log)

            res = json.loads((Path(td) / "pose_shot_probe_result.json").read_text(encoding="utf-8"))
            self.assertEqual(set(res["modes_before"].values()), {"QUATERNION"})
            self.assertGreater(res["action_quat_axis_peak"], 0.01)
            self.assertEqual(res["cycles_before"], "CYCLES")
            self.assertEqual(res["constraints_before"],
                             [["PS_TEST_ACTIVE", False], ["PS_TEST_MUTED", True]])

            for run in res["runs"]:
                tag = run["tag"]
                self.assertEqual(run["rc"], 0, tag)
                self.assertTrue(run["pose_equal"], tag)
                self.assertTrue(run["scene_equal"], tag)
                self.assertTrue(run["blocks_equal"], tag)
                self.assertTrue(run["action_equal"], tag)
                self.assertTrue(run["sheet_exists"], tag)
                self.assertTrue(run["heat_json_exists"], tag)
                self.assertTrue(run["manifest_exists"], tag)
                self.assertGreaterEqual(len(run["shot_files"]), 6, (tag, run["shot_files"]))
                self.assertEqual(run["sheet_size"], [480, 440], tag)
                self.assertEqual(run["shot_size"], [160, 220], tag)
                for key in ("extra_objects", "extra_cameras", "extra_curves",
                            "extra_materials", "extra_images"):
                    self.assertEqual(run[key], [], (tag, key, run[key]))

            exc = res["exc"]
            self.assertTrue(exc["raised"])
            self.assertTrue(exc["pose_equal"])
            self.assertTrue(exc["scene_equal"])
            self.assertTrue(exc["blocks_equal"])
            self.assertTrue(exc["action_equal"])
            for key in ("extra_objects", "extra_cameras", "extra_curves",
                        "extra_materials", "extra_images"):
                self.assertEqual(exc[key], [], (key, exc[key]))

            r3 = res["r3"]
            self.assertEqual(r3["rc"], 0)
            self.assertTrue(r3["pose_equal"])
            self.assertTrue(r3["scene_equal"])
            self.assertTrue(r3["blocks_equal"])
            self.assertTrue(r3["action_equal"])
            self.assertTrue(r3["sheet_exists"])


if __name__ == "__main__":
    unittest.main()
