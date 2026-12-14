"""test_skirt_calib_matrix.py — 标定采样矩阵的计划自检 + 汇总口径（纯 python）

钉三件事：
1. 计划必须满足 2026-12-14 裁决的采样设计：rest/mild/medium/severe 四档、左右双侧、
   至少 5 件资产的启动线、reference 规则（未驱动帧 / 全段最小值只作诊断 / 不一致要报差异）。
2. 编排层不产生第二把尺：每格命令都调同一个 `skirt_pose_frames.py`，参数逐项可控。
3. 汇总口径：peak 带帧号、Δ 用声明的 rest、全段最小值只落在诊断字段里。

不跑 Blender：矩阵的实跑由 `skirt/skirt_calib_matrix.py` 负责，这里只验计划与汇总；
已落盘的矩阵文件若存在，一并校验覆盖率与状态。
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # _rigcheck/
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "skirt"))

import skirt_calib_matrix as M  # noqa: E402

PLAN = json.loads((HERE / "configs" / "skirt_calib_matrix.json").read_text(encoding="utf-8"))
MATRIX_P = HERE / "baselines" / "skirt_calib_matrix.json"


def _clone(obj):
    return json.loads(json.dumps(obj))


class PlanDesign(unittest.TestCase):
    def test_real_plan_is_valid(self):
        self.assertEqual(M.plan_errors(PLAN), [])

    def test_requires_four_pose_classes(self):
        p = _clone(PLAN)
        p["pose_classes"] = [c for c in p["pose_classes"] if c["id"] != "severe"]
        self.assertTrue(any("severe" in e for e in M.plan_errors(p)), M.plan_errors(p))

    def test_requires_both_directions(self):
        p = _clone(PLAN)
        p["directions"] = [d for d in p["directions"] if d["id"] == "left"]
        self.assertTrue(any("right" in e for e in M.plan_errors(p)), M.plan_errors(p))

    def test_requires_five_assets_threshold(self):
        p = _clone(PLAN)
        p["min_assets_for_calibration"] = 3
        self.assertTrue(any("< 5" in e for e in M.plan_errors(p)), M.plan_errors(p))

    def test_reference_rules_enforced(self):
        bads = [
            (lambda p: p["reference_rule"].update(source="driven_frame"), "undriven_pose"),
            (lambda p: p["reference_rule"].update(all_frames_min_is_diagnostic_only=False),
             "diagnostic_only"),
            (lambda p: p["reference_rule"].update(on_mismatch="pick_smaller"), "report_difference"),
            (lambda p: p["reference_rule"].update(frames=[1]), "两帧"),
        ]
        for mutate, needle in bads:
            p = _clone(PLAN)
            mutate(p)
            errs = M.plan_errors(p)
            self.assertTrue(any(needle in e for e in errs), (needle, errs))

    def test_rest_must_be_first(self):
        p = _clone(PLAN)
        p["pose_classes"].insert(0, {"id": "warmup", "angle_deg": 5})
        self.assertTrue(any("第一档" in e for e in M.plan_errors(p)), M.plan_errors(p))


class CommandShape(unittest.TestCase):
    def test_cell_command_uses_shared_measurement(self):
        asset = PLAN["assets"][0]
        cmd = M.command_for("fake-blender", Path("/x.blend"), asset, "DEF-thigh.R", 35, "t")
        self.assertIn(str(M.POSE_FRAMES), cmd, "每格必须走同一个测量实现")
        self.assertEqual(cmd[cmd.index("--bone") + 1], "DEF-thigh.R")
        self.assertEqual(cmd[cmd.index("--angle") + 1], "35")
        self.assertIn("DEF-thigh.R", cmd[cmd.index("--legbones") + 1],
                      "右向格必须把右腿骨算进腿面")
        self.assertIn("THRESH=10.0", cmd, "计数线只走 legacy 单点线，矩阵不另设阈值")


class SummaryShape(unittest.TestCase):
    ROWS = [{"f": 1, "depth": 5.0, "n": 0}, {"f": 26, "depth": 2.0, "n": 0},
            {"f": 34, "depth": 12.0, "n": 7}, {"f": 60, "depth": 5.0, "n": 0}]

    def test_peak_frame_and_delta(self):
        s = M.summarize(self.ROWS, 5.0)
        self.assertEqual((s["peak_mm"], s["peak_frame"], s["delta_mm"], s["max_points"]),
                         (12.0, 34, 7.0, 7))
        self.assertEqual(len(s["absolute_curve"]), 4)
        self.assertEqual(s["delta_curve"][2], 7.0)

    def test_all_frames_min_is_diagnostic_only(self):
        s = M.summarize(self.ROWS, 5.0)
        self.assertEqual(s["diagnostic_all_frames_min"]["f"], 26)
        self.assertIn("不是 rest 基准", s["diagnostic_all_frames_min"]["note"])
        self.assertNotIn("2.0", (s["delta_mm"],))     # 最小值不许混进 Δ

    def test_rest_uses_declared_value_not_min(self):
        s = M.summarize(self.ROWS, 5.0)
        self.assertEqual(s["delta_mm"], 7.0)          # 12 − 5，而不是 12 − 2


class LandedMatrix(unittest.TestCase):
    def setUp(self):
        if not MATRIX_P.is_file():
            self.skipTest("矩阵还没跑过：%s" % MATRIX_P)

    def test_matrix_shape(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        cov = m["coverage"]
        self.assertEqual(cov["pose_classes"], 4)
        self.assertEqual(cov["directions"], 2)
        self.assertLess(cov["assets_sampled"], cov["assets_required"],
                        "当前应低于 5 件启动线；一旦达到要显式改状态而不是悄悄变绿")
        self.assertEqual(m["calibration_status"], "insufficient_evidence")
        self.assertIsNone(m["thresholds"]["max_delta_mm"])
        self.assertIsNone(m["thresholds"]["max_absolute_mm"])

    def test_each_asset_reference(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            ref = a["reference"]
            self.assertEqual(ref["source"], "undriven_pose")
            self.assertTrue(ref["consistent"], a["asset_id"])
            self.assertEqual(len(ref["frames"]), 2)
            self.assertEqual(len(a["cells"]), 6, "3 档 × 2 侧")
            for c in a["cells"]:
                self.assertIn("peak_frame", c)
                self.assertGreater(c["absolute_curve"][c["peak_frame"] - 1], 0)

    def test_quality_labels_still_open(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        self.assertTrue(all(a["quality_label"] is None for a in m["assets"]),
                        "人工质量判断未做之前，矩阵不得宣称可标定")


class RightSideExposedAsymmetry(unittest.TestCase):
    """留一条事实钉子：双侧采样已经抓到 miko 系列左右不对称，证明双侧不是凑数。"""

    def test_asymmetry_is_visible(self):
        if not MATRIX_P.is_file():
            self.skipTest("矩阵还没跑过")
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        card2 = [a for a in m["assets"] if "card2" in a["asset_id"]][0]
        right = max(c["peak_mm"] for c in card2["cells"] if c["direction"] == "right")
        left = max(c["peak_mm"] for c in card2["cells"] if c["direction"] == "left")
        self.assertGreater(right, left + 10,
                           "card2 右向峰值应显著高于左向（实测 38.85 vs 19.63）：%s / %s" % (right, left))


if __name__ == "__main__":
    unittest.main(verbosity=2)
