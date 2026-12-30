"""spring_probe 离线测试（stdlib unittest，不开 Blender）。

两层口径（docs/1114）：

* **默认（不置环境变量）**：只跑纯 Python 解析断言——humanoid 命中、链名/链节数、
  逐节参数、collider 数。不依赖 node / three / three-vrm。
* **置 `RIGCHECK_SPRING=1`**：追加 node 无头运行时测量测试，并用仓内 fixture 的
  `baseline.json` 做容差比对（不要求逐位相等；容差与依据写在 baseline.json 的
  `tolerance` 段）。node_modules 找不到时该组 skip，并给安装命令。

跑法：
    cd _rigcheck && python -m unittest test_spring_probe
    cd _rigcheck && RIGCHECK_SPRING=1 python -m unittest test_spring_probe
"""
import json
import os
import unittest
from pathlib import Path

from spring import spring_probe as sp

FIXTURE_DIR = Path(__file__).parent.parent / "fixtures" / "spring"
GLB = FIXTURE_DIR / "min_hair_4j.vrm.glb"
BASELINE = json.loads((FIXTURE_DIR / "baseline.json").read_text(encoding="utf-8"))

# 容差常量（与 baseline.json tolerance 段同源；这里钉死进测试，避免读数文件被改后放宽判据）。
DROOP_REL, DROOP_ABS_MM = BASELINE["tolerance"]["droop_mm_3d"]["rel"], BASELINE["tolerance"]["droop_mm_3d"]["abs_mm"]
STEP_MAX_REL, STEP_MAX_ABS_MM = BASELINE["tolerance"]["step_max_disp_mm"]["rel"], BASELINE["tolerance"]["step_max_disp_mm"]["abs_mm"]
OVERSHOOT_ABS_MM = BASELINE["tolerance"]["overshoot_vs_rigid_mm"]["abs_mm"]
PEAK_FRAME_TOL = BASELINE["tolerance"]["step_peak_frame"]["frames"]
SETTLE_FRAME_TOL = BASELINE["tolerance"]["lag_settle_frame"]["frames"]


def _within(value: float, baseline: float, rel: float, abs_mm: float) -> bool:
    """相对带 + 绝对地板：|Δ| ≤ max(abs_mm, |baseline|·rel)。"""
    return abs(value - baseline) <= max(abs_mm, abs(abs(baseline) * rel))


class SpringParseTests(unittest.TestCase):
    """纯 Python 解析层断言（任何环境都跑，不开 node）。"""

    @classmethod
    def setUpClass(cls):
        if not GLB.is_file():
            raise unittest.SkipTest(f"fixture 缺失：{GLB}")
        cls.report = sp.parse_vrm(GLB)

    def test_humanoid_hits_all_required_bones(self):
        h = self.report["humanoid"]
        self.assertEqual(h["hitCount"], BASELINE["parse"]["humanoid_hit"])
        self.assertEqual(h["requiredTotal"], BASELINE["parse"]["humanoid_required"])
        hit = [b["bone"] for b in h["bones"] if b["hit"]]
        self.assertEqual(len(hit), BASELINE["parse"]["humanoid_hit"])

    def test_spring_chain_and_joint_names(self):
        s = self.report["spring"]
        self.assertEqual(s["chainCount"], BASELINE["parse"]["chain_count"])
        self.assertEqual(s["jointCount"], BASELINE["parse"]["joint_count"])
        joints = [j["name"] for j in s["chains"][0]["joints"]]
        self.assertEqual(joints, BASELINE["parse"]["joint_names"])

    def test_joint_parameters(self):
        joint = self.report["spring"]["chains"][0]["joints"][0]
        self.assertAlmostEqual(joint["stiffness"], BASELINE["parse"]["stiffness"])
        self.assertAlmostEqual(joint["dragForce"], BASELINE["parse"]["dragForce"])
        self.assertAlmostEqual(joint["gravityPower"], BASELINE["parse"]["gravityPower"])
        self.assertEqual([round(x, 3) for x in joint["gravityDir"]],
                         BASELINE["parse"]["gravityDir"])
        self.assertAlmostEqual(joint["hitRadius"], BASELINE["parse"]["hitRadius"])

    def test_capsule_geometry_retained(self):
        from unittest.mock import patch
        doc = sp.read_glb_doc(GLB)
        shape = {"capsule": {"offset": [0, 0, 0], "tail": [0, .2, 0], "radius": .05}}
        doc["extensions"]["VRMC_springBone"]["colliders"] = [{"node": 0, "shape": shape}]
        with patch.object(sp, "read_glb_doc", return_value=doc):
            result = sp.parse_vrm(GLB)["spring"]
        self.assertEqual(result["colliders"][0]["shape"], shape)

    def test_colliders_empty(self):
        s = self.report["spring"]
        self.assertEqual(s["colliderCount"], BASELINE["parse"]["collider_count"])
        self.assertEqual(len(s["colliderGroups"]), BASELINE["parse"]["collider_group_count"])


@unittest.skipUnless(os.environ.get("RIGCHECK_SPRING") == "1",
                     "置 RIGCHECK_SPRING=1 才跑 node 运行时测量（默认 SKIP）")
class SpringRuntimeTests(unittest.TestCase):
    """node 无头测量：解析一致 + 垂落/位移/超调读数在基线容差内。"""

    @classmethod
    def setUpClass(cls):
        try:
            cls.runtime = sp.run_runtime(GLB)
        except sp.SpringProbeError as e:
            raise unittest.SkipTest(f"node 依赖/运行不可用：{e}") from e
        cls.metrics = cls.runtime["runtime"]["metrics"]
        cls.node_parse = cls.runtime["parse"]

    def test_node_collider_index_zero(self):
        import tempfile
        from spring.spring_inject import read_glb, write_glb
        doc, binary = read_glb(GLB)
        sb = doc["extensions"]["VRMC_springBone"]
        node = sb["springs"][0]["joints"][0]["node"]
        shape = {"sphere": {"offset": [0, 0, 0], "radius": .01}}
        sb["colliders"] = [{"node": node, "shape": shape}]
        sb["colliderGroups"] = [{"name": "cg", "colliders": [0]}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "indexed.glb"
            write_glb(path, doc, binary)
            actual = sp.run_runtime(path)["parse"]["spring"]
            expected = sp.parse_vrm(path)["spring"]
            for key in ("colliderGroups", "colliders"):
                self.assertEqual(actual[key], expected[key])

    def test_node_parse_agrees_with_python_parse(self):
        py = sp.parse_vrm(GLB)
        self.assertEqual(self.node_parse["humanoid"]["hitCount"],
                         py["humanoid"]["hitCount"])
        py_joints = [j["name"] for j in py["spring"]["chains"][0]["joints"]]
        node_joints = [j["name"] for j in self.node_parse["spring"]["chains"][0]["joints"]]
        self.assertEqual(node_joints, py_joints)
        self.assertEqual(self.node_parse["spring"]["chainCount"], py["spring"]["chainCount"])

    def test_droop_within_tolerance(self):
        base = BASELINE["runtime"]
        self.assertTrue(
            _within(self.metrics["droopMm"], base["droop_mm_3d"], DROOP_REL, DROOP_ABS_MM),
            f"3D 垂落 {self.metrics['droopMm']:.2f}mm 偏离基线 {base['droop_mm_3d']}mm "
            f"超 ±{DROOP_ABS_MM}mm/±{DROOP_REL:.0%} 带",
        )
        self.assertTrue(
            _within(self.metrics["droopYMm"], base["droop_mm_y"], DROOP_REL, DROOP_ABS_MM),
            f"Y 向垂落 {self.metrics['droopYMm']:.2f}mm 偏离基线 {base['droop_mm_y']}mm",
        )

    def test_step_displacement_within_tolerance(self):
        base = BASELINE["runtime"]
        self.assertTrue(
            _within(self.metrics["stepMaxDispMm"], base["step_max_disp_mm"],
                    STEP_MAX_REL, STEP_MAX_ABS_MM),
            f"阶跃最大位移 {self.metrics['stepMaxDispMm']:.2f}mm 偏离基线 {base['step_max_disp_mm']}mm",
        )
        self.assertLessEqual(
            abs(self.metrics["stepPeakFrame"] - base["step_peak_frame"]), PEAK_FRAME_TOL,
            f"峰值帧 {self.metrics['stepPeakFrame']} 偏离基线帧 {base['step_peak_frame']} 超 ±{PEAK_FRAME_TOL}",
        )

    def test_overshoot_and_settle_within_tolerance(self):
        base = BASELINE["runtime"]
        self.assertLessEqual(
            abs(self.metrics["overshootVsRigidMm"] - base["overshoot_vs_rigid_mm"]),
            OVERSHOOT_ABS_MM,
            f"超 rigid {self.metrics['overshootVsRigidMm']:.2f}mm 偏离基线 {base['overshoot_vs_rigid_mm']}mm "
            f"超 ±{OVERSHOOT_ABS_MM}mm",
        )
        self.assertLessEqual(
            abs(self.metrics["lagSettleFrame"] - base["lag_settle_frame"]), SETTLE_FRAME_TOL,
            f"收敛帧 {self.metrics['lagSettleFrame']} 偏离基线帧 {base['lag_settle_frame']} 超 ±{SETTLE_FRAME_TOL}",
        )

    def test_series_frame_count_matches_config(self):
        cfg = self.runtime["config"]
        self.assertEqual(len(self.runtime["runtime"]["series"]), cfg["totalFrames"] + 1)
        self.assertEqual(cfg["staticFrames"] + cfg["stepFrames"], cfg["totalFrames"])


if __name__ == "__main__":
    unittest.main()
