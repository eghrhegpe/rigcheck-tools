"""test_skirt_pen_cause.py — 原因分析证据（baselines/skirt_pen_cause.json）的算术自洽钉子

钉什么：
    这份文件是「为什么这么深」的唯一证据源。里面每个结论句都能由同文件的读数复算出来，
    所以这里不重跑 Blender，只校验**读数与结论对得上**：

      structure  权重份额加起来是 100；裙骨 8 列 × 3 层 + ROOT = 25；列尖等距 45°、半径零散差
      frozen     「不吃腿带几乎没动」：p95 ≤ max；且 max < 5mm（结论句成立的前提）
      sweep      「37→40° 跳变」= 两点读数差；「40° 后变浅」；左腿全段平坦
      asymmetry  左右腿 bbox 差 = R − L；权重两侧差 ≤ 1 个百分点（结论：差在腿，不在权重）
      attrib     「21% 吃腿 / 79% 不动」：深点份额在 0.15–0.30；邻边拉伸 ≈1（无撕裂）
      refs       每条外部资料都有 url + claim + supports + not_proof（区分「支持什么/不证明什么」）
      阈值       全文不许出现 threshold/limit/pass/fail 之类的判定字段（两条阈值仍是 null）

失败语义：
    文件缺失或任一断言不成立 → FAIL（说明读数被改过、或结论句超出了读数支持的范围）。
    阈值仍为 null 时，本文件不参与任何 PASS/FAIL 判定——它只保证证词没被改。
"""
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # _rigcheck/
BASE = json.loads((HERE / "baselines" / "skirt_pen_cause.json").read_text(encoding="utf-8"))


def _walk(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, path + "/" + str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, path + "/%d" % i)
    else:
        yield path, node


class Structure(unittest.TestCase):
    def test_schema(self):
        self.assertEqual(BASE["schema"], "skirt_pen_cause/1")

    def test_chain_counts(self):
        s = BASE["skirt_skeleton"]
        self.assertEqual(s["bone_count"], s["columns"] * s["layers_per_column"] + 1)
        self.assertEqual(s["angular_gap_deg"], 360.0 / s["columns"])
        self.assertEqual(s["tip_radius_spread_m"], 0.0)
        self.assertEqual(s["constraints_on_skirt_chain"], [])
        self.assertFalse(s["has_action"])

    def test_weight_shares_sum_to_100(self):
        for asset, w in BASE["weights"]["cloth_long"].items():
            total = sum(w["share_pct"].values())
            self.assertAlmostEqual(total, 100.0, delta=0.3, msg=asset)
            self.assertGreater(w["share_pct"]["SKIRT"], 80.0, asset)
            self.assertLess(w["share_pct"]["DEF-thigh"], 20.0, asset)

    def test_top_does_not_use_skirt_or_thigh(self):
        for asset, w in BASE["weights"]["cloth_top"].items():
            if not isinstance(w, dict):
                continue
            self.assertEqual(w["share_pct"]["SKIRT"], 0.0, asset)
            self.assertEqual(w["share_pct"]["DEF-thigh"], 0.0, asset)


class Frozen(unittest.TestCase):
    def test_band_does_not_follow(self):
        f = BASE["frozen_test"]
        for asset in ("card1_chain_skirt", "card2_chain_skirt"):
            row = f[asset]
            self.assertLessEqual(row["blind_p95_disp_mm"], row["blind_max_disp_mm"], asset)
            self.assertLess(row["blind_max_disp_mm"], 5.0, asset)
            self.assertLess(row["blind_verts"],
                            BASE["weights"]["cloth_long"][asset]["verts"], asset)


class Sweep(unittest.TestCase):
    def setUp(self):
        self.sw = BASE["angle_sweep"]["card2_chain_skirt"]
        self.r = {r["deg"]: r["max_mm"] for r in self.sw["right"]}
        self.l = {r["deg"]: r["max_mm"] for r in self.sw["left"]}

    def test_jump_matches_rows(self):
        j = self.sw["right_jump"]
        self.assertAlmostEqual(self.r[j["to_deg"]] - self.r[j["from_deg"]], j["delta_mm"], delta=0.05)

    def test_not_monotonic(self):
        self.assertGreater(self.r[40], self.r[37])
        self.assertLess(self.r[50], self.r[40])

    def test_left_is_flat(self):
        self.assertLess(max(self.l.values()) - min(self.l.values()), 6.0)

    def test_vertex_switch(self):
        a, b = self.sw["right_jump"]["vertex_switch"]
        self.assertNotEqual(a, b)


class Asymmetry(unittest.TestCase):
    def test_weights_are_symmetric(self):
        w = BASE["left_right_asymmetry_source"]["weights"]["card2_chain_skirt"]
        self.assertLessEqual(abs(w["L_share_sum_pct"] - w["R_share_sum_pct"]), 1.0)

    def test_leg_bbox_delta_is_r_minus_l(self):
        for asset, row in BASE["left_right_asymmetry_source"]["legs"].items():
            for i in range(3):
                self.assertAlmostEqual(
                    row["leg_R"]["bbox_mm"][i] - row["leg_L"]["bbox_mm"][i],
                    row["bbox_delta_mm"][i], delta=0.5, msg=asset)
            self.assertEqual(row["leg_R"]["verts"] - row["leg_L"]["verts"], row["vert_delta"], asset)


class Attribution(unittest.TestCase):
    def test_deepest_points_sit_on_the_21_percent_band(self):
        for asset in ("card2_chain_skirt", "card1_chain_skirt"):
            row = BASE["penetration_attribution"][asset]
            self.assertTrue(0.15 <= row["deepest"]["thigh_weight_share"] <= 0.30, asset)
            self.assertGreater(row["pen_thigh_share_avg"], row["mesh_thigh_share_avg"], asset)

    def test_no_stretching(self):
        for asset in ("card2_chain_skirt", "card1_chain_skirt"):
            d = BASE["penetration_attribution"][asset]["deepest"]
            self.assertTrue(0.9 <= d["edge_stretch_max"] <= 1.1, asset)


class ExternalRefs(unittest.TestCase):
    def test_each_ref_says_what_it_does_not_prove(self):
        refs = BASE["external_refs"]
        self.assertGreaterEqual(len(refs), 5)
        for r in refs:
            self.assertTrue(r["url"].startswith("http"), r["url"])
            for k in ("claim", "supports", "not_proof"):
                self.assertGreaterEqual(len(r[k]), 8, "%s:%s" % (r["url"], k))


class NoThresholds(unittest.TestCase):
    BANNED = ("threshold", "pass_mm", "fail_mm", "limit_mm", "verdict")

    def test_no_judgement_fields(self):
        bad = [p for p, _ in _walk(BASE) if any(b in p.lower() for b in self.BANNED)]
        self.assertEqual(bad, [])

    def test_status_keeps_null(self):
        note = json.dumps(BASE["conclusion"], ensure_ascii=False)
        self.assertIn("null", note)
        self.assertIn("INSUFFICIENT_EVIDENCE", note)


if __name__ == "__main__":
    unittest.main(verbosity=2)