"""test_skirt_column_gap.py — 列间缝证据（baselines/skirt_column_gap.json）的算术钉子

钉什么：
    ① 三个桶（列上 / 中间 / 缝里）点数相加等于超阈点数，百分比同源；
    ② 两工况同角对照（43°）、同一批列方位（8 列 45° 等分）；
    ③ 结论句「跟随之后残余集中在正前单列」必须由 points_per_column 复算得出；
    ④ 全文不出现阈值字段。

失败语义：文件缺、桶加不起来、结论与逐列计数不符 → FAIL。
"""
import json
from pathlib import Path

import unittest

HERE = Path(__file__).resolve().parent.parent
DOC = json.loads((HERE / "baselines" / "skirt_column_gap.json").read_text(encoding="utf-8"))


def _case(mode):
    return next(c for c in DOC["cases"] if c["follow_mode"] == mode)


class Shape(unittest.TestCase):
    def test_schema_and_modes(self):
        self.assertEqual(DOC["schema"], "skirt_column_gap/1")
        self.assertEqual([c["follow_mode"] for c in DOC["cases"]], ["static", "bone_follow"])

    def test_same_angle_and_columns(self):
        self.assertEqual(DOC["pose"]["angle_deg"], 43.0)
        self.assertEqual(DOC["columns"]["count"], 8)
        self.assertEqual(DOC["columns"]["gap_deg"], 360.0 / DOC["columns"]["count"])
        self.assertEqual(len(DOC["columns"]["azimuth_deg"]), 8)


class Buckets(unittest.TestCase):
    def test_buckets_sum_to_points(self):
        for c in DOC["cases"]:
            self.assertEqual(sum(c["bucket"].values()), c["points_over_10mm"], c["follow_mode"])

    def test_pct_matches_counts(self):
        for c in DOC["cases"]:
            n = c["points_over_10mm"]
            for k, v in c["bucket"].items():
                self.assertAlmostEqual(c["bucket_pct"][k], round(v / n * 100.0, 1), delta=0.05)

    def test_per_column_sums_to_points(self):
        for c in DOC["cases"]:
            self.assertEqual(sum(c["points_per_column"].values()), c["points_over_10mm"])


class Claims(unittest.TestCase):
    def test_static_hits_the_gaps(self):
        s = _case("static")
        self.assertGreater(s["bucket_pct"]["in_gap"], 50.0)

    def test_follow_concentrates_on_one_column(self):
        b = _case("bone_follow")
        top = max(b["points_per_column"].values())
        self.assertGreaterEqual(top / b["points_over_10mm"], 0.8)
        self.assertEqual(int(max(b["points_per_column"], key=b["points_per_column"].get)), 2)


class NoThresholds(unittest.TestCase):
    def test_no_judgement_fields(self):
        blob = json.dumps(DOC, ensure_ascii=False)
        for bad in ("max_delta_mm", "max_absolute_mm", '"pass', '"fail'):
            self.assertNotIn(bad, blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)