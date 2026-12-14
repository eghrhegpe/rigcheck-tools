"""test_skirt_follow_experiment.py — static vs bone_follow 对照（baselines/skirt_follow_experiment.json）

钉什么：
    ① 每格必须两种工况都在，且 protocol_id 不同（工况身份不能混）；
    ② static 侧 `follow_config_id=null`，bone_follow 侧是 16 位参数指纹；
    ③ 降幅算术自洽：reduction_mm = static − bone_follow、reduction_pct 同源；
    ④ 汇总与逐格一致：worst_static / worst_bone_follow 必须是表里的真实行；
    ⑤ 全表不许出现阈值字段（两条阈值仍 null，本表只做对照）。

失败语义：
    文件缺、格数不是 36、任一格少一种工况、协议 id 相同、算术对不上 → FAIL。
    本文件不判定「差多少算合格」——那是要人给标签之后的事。
"""
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # _rigcheck/
EXP = json.loads((HERE / "baselines" / "skirt_follow_experiment.json").read_text(encoding="utf-8"))


def _cells():
    return [c for a in EXP["assets"] for c in a["cells"]]


class Shape(unittest.TestCase):
    def test_schema(self):
        self.assertEqual(EXP["schema"], "skirt_follow_experiment/1")

    def test_cell_count(self):
        self.assertEqual(len(_cells()), 36, "2 资产 × 3 运动 × 3 档 × 2 侧")
        self.assertEqual(len(EXP["assets"]), 2)

    def test_both_modes_present(self):
        for c in _cells():
            self.assertEqual(set(c["modes"]), {"static", "bone_follow"})


class Identity(unittest.TestCase):
    def test_protocol_ids_differ(self):
        for c in _cells():
            self.assertNotEqual(c["modes"]["static"]["protocol_id"],
                                c["modes"]["bone_follow"]["protocol_id"])

    def test_static_has_no_config(self):
        for c in _cells():
            self.assertIsNone(c["modes"]["static"]["follow_config_id"])

    def test_follow_config_is_fingerprint(self):
        ids = {c["modes"]["bone_follow"]["follow_config_id"] for c in _cells()}
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(ids.pop()), 16)

    def test_summary_flags_all_changed(self):
        self.assertTrue(EXP["summary"]["cells_all_changed_protocol"])


class Arithmetic(unittest.TestCase):
    def test_reduction_is_static_minus_follow(self):
        for c in _cells():
            s = c["modes"]["static"]["peak_mm"]
            b = c["modes"]["bone_follow"]["peak_mm"]
            self.assertAlmostEqual(c["effect"]["reduction_mm"], s - b, delta=0.01)
            self.assertAlmostEqual(c["effect"]["reduction_pct"],
                                   round((s - b) / s * 100.0, 1), delta=0.03)
            self.assertEqual(c["effect"]["points_delta"],
                             c["modes"]["bone_follow"]["points_at_peak"]
                             - c["modes"]["static"]["points_at_peak"])

    def test_summary_worst_rows_exist(self):
        rows = _cells()
        ws = EXP["summary"]["worst_static"]
        wb = EXP["summary"]["worst_bone_follow"]
        self.assertTrue(any(c["motion_family"] == ws["motion_family"]
                            and c["pose_class"] == ws["pose_class"]
                            and c["direction"] == ws["direction"]
                            and c["modes"]["static"]["peak_mm"] == ws["peak_mm"] for c in rows))
        self.assertTrue(any(c["motion_family"] == wb["motion_family"]
                            and c["pose_class"] == wb["pose_class"]
                            and c["direction"] == wb["direction"]
                            and c["modes"]["bone_follow"]["peak_mm"] == wb["peak_mm"] for c in rows))

    def test_summary_matches_rows(self):
        rows = _cells()
        self.assertEqual(EXP["summary"]["worst_static"]["peak_mm"],
                         max(c["modes"]["static"]["peak_mm"] for c in rows))
        self.assertEqual(EXP["summary"]["worst_bone_follow"]["peak_mm"],
                         max(c["modes"]["bone_follow"]["peak_mm"] for c in rows))


class Findings(unittest.TestCase):
    """这四条是「下一轮该投哪」的判据，写死在这儿防止读数被悄悄改。"""

    def _cell(self, asset, fam, pose, direction):
        a = next(a for a in EXP["assets"] if a["asset_id"] == asset)
        return next(c for c in a["cells"] if c["motion_family"] == fam
                    and c["pose_class"] == pose and c["direction"] == direction)

    def test_follow_kills_the_89mm_case(self):
        c = self._cell("miko_card2_full_body_skirt", "hip_flexion", "severe", "right")
        self.assertGreaterEqual(c["effect"]["reduction_pct"], 70.0)
        self.assertLess(c["modes"]["bone_follow"]["peak_mm"], 25.0)

    def test_worst_after_follow_is_no_longer_flexion(self):
        self.assertNotEqual(EXP["summary"]["worst_bone_follow"]["motion_family"], "hip_flexion")

    def test_abduction_severe_barely_moves(self):
        c = self._cell("miko_card2_full_body_skirt", "hip_abduction", "severe", "right")
        self.assertLess(abs(c["effect"]["reduction_pct"]), 20.0)
        self.assertGreater(c["modes"]["bone_follow"]["points_at_peak"],
                           c["modes"]["static"]["points_at_peak"])

    def test_card1_has_a_floor_follow_cannot_move(self):
        a = next(a for a in EXP["assets"] if a["asset_id"] == "miko_full_body_skirt")
        reds = [c["effect"]["reduction_pct"] for c in a["cells"]]
        self.assertLess(max(reds), 80.0)
        self.assertTrue(all(c["modes"]["bone_follow"]["peak_mm"] > 4.0 for c in a["cells"]))

    def test_follow_is_not_monotonic(self):
        reds = [c["effect"]["reduction_pct"] for c in _cells()]
        self.assertLess(min(reds), 0.0, "至少有一格被跟随推得更深")
        self.assertLess(EXP["summary"]["reduction_pct_median"], 25.0)


class NoThresholds(unittest.TestCase):
    def test_only_null_thresholds(self):
        blob = json.dumps(EXP, ensure_ascii=False)
        for bad in ("max_delta_mm", "max_absolute_mm"):
            self.assertNotIn(bad, blob)
        self.assertIn("不产生阈值", EXP["summary"]["note"])


if __name__ == "__main__":
    unittest.main(verbosity=2)