# -*- coding: utf-8 -*-
"""拉伸退化判据的负控（Task #8，2026-12-13）

用户裁决的口径：绝对伸长 p95 主判、比值辅助、超阈边+跨度佐证、双门确认；
口径不可比时 INCOMPARABLE，不许判 PASS。本文件按用户列的 7 条负控逐条对齐，
外加配置外置、旧口径复现、并列输出三组。

每条都断言「具体状态」，不是「不崩」——状态词错了，判据就等于没有。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from core import stretch_gate as SG  # noqa: E402

CFG = {"abs_margin_mm": 0.3, "ratio_margin": 1.02}

BASE = {
    "schema_version": "v2",
    "absolute_p95_mm": 11.34, "ratio_p95": 3.06, "over_threshold_edges": 24,
    "affected_span_mm": 30.0,
    "rest_sha": "rest-aa", "edge_set_sha": "edges-bb", "stat": "edge_p95",
    "unit": "mm", "sample": "edge",
}


def cur(**kw):
    d = dict(BASE)
    d.update(kw)
    return d


class TestClassify(unittest.TestCase):
    """用户列的 7 条负控 + 本次争议的真实读数。"""

    def test_real_numbers_are_measurement_sensitive(self):
        """本次争议：比值 3.06→3.23（+5.6%），绝对 p95 11.34→11.14（-1.8%）。"""
        r = SG.classify(BASE, cur(ratio_p95=3.232, absolute_p95_mm=11.14), CFG)
        self.assertEqual(r["verdict"], "MEASUREMENT_SENSITIVE")
        self.assertTrue(r["flags"]["ratio_worse"])
        self.assertFalse(r["flags"]["absolute_worse"])

    def test_ratio_up_absolute_down(self):
        """负控 1：比值升、绝对伸长降 → 不是质量退化。"""
        r = SG.classify(BASE, cur(ratio_p95=3.40, absolute_p95_mm=10.90), CFG)
        self.assertEqual(r["verdict"], "MEASUREMENT_SENSITIVE")

    def test_ratio_down_absolute_up(self):
        """负控 2：比值降、绝对伸长升 → 绝对恶化但缺第二证据，只留标记。"""
        r = SG.classify(BASE, cur(ratio_p95=3.00, absolute_p95_mm=12.10), CFG)
        self.assertEqual(r["verdict"], "NO_CONFIRMED_REGRESSION")
        self.assertTrue(r["flags"]["absolute_only"], "绝对量恶化了却没留标记，等于把主判据丢了")

    def test_both_up_with_spread_is_regression(self):
        """负控 3：两者同时上升，且条数增+跨度不减 → REGRESSION。"""
        r = SG.classify(BASE, cur(ratio_p95=3.40, absolute_p95_mm=12.10,
                                  over_threshold_edges=30, affected_span_mm=34.0), CFG)
        self.assertEqual(r["verdict"], "REGRESSION")

    def test_both_up_without_spread_is_warning(self):
        """负控 7：超阈边增加但空间影响范围缩小 → 不许升到 REGRESSION。"""
        r = SG.classify(BASE, cur(ratio_p95=3.40, absolute_p95_mm=12.10,
                                  over_threshold_edges=30, affected_span_mm=18.0), CFG)
        self.assertEqual(r["verdict"], "WARNING")
        self.assertFalse(r["flags"]["edges_worse"])

    def test_both_down(self):
        """负控 4：两者同时下降 → 无confirmed回归。"""
        r = SG.classify(BASE, cur(ratio_p95=2.90, absolute_p95_mm=10.80,
                                  over_threshold_edges=18, affected_span_mm=26.0), CFG)
        self.assertEqual(r["verdict"], "NO_CONFIRMED_REGRESSION")


class TestEvidenceGap(unittest.TestCase):
    """佐证维度缺失：不许拿默认值补，也不许升到 REGRESSION（「佐证只佐证」）。"""

    def test_no_span_blocks_regression(self):
        b = {k: v for k, v in BASE.items() if k != "affected_span_mm"}
        c = {k: v for k, v in cur(ratio_p95=3.40, absolute_p95_mm=12.10,
                                  over_threshold_edges=30).items() if k != "affected_span_mm"}
        r = SG.classify(b, c, CFG)
        self.assertEqual(r["verdict"], "WARNING", "缺空间跨度却判成 REGRESSION，等于拿没测的当证据")
        self.assertIn("affected_span_mm", r["flags"]["evidence_gap"])

    def test_real_readout_without_span(self):
        """本次争议的真实读数里只有点数（24→8），没有 z 跨度：仍是 MEASUREMENT_SENSITIVE。"""
        b = {k: v for k, v in BASE.items() if k != "affected_span_mm"}
        c = {k: v for k, v in cur(ratio_p95=3.232, absolute_p95_mm=11.14,
                                  over_threshold_edges=8).items() if k != "affected_span_mm"}
        r = SG.classify(b, c, CFG)
        self.assertEqual(r["verdict"], "MEASUREMENT_SENSITIVE")
        self.assertIn("affected_span_mm", r["flags"]["evidence_gap"])
        self.assertIn("佐证缺", SG.report(r))


class TestSchemaContract(unittest.TestCase):
    """Expand-and-Contract 的 Expand 期：v1 历史只读，v2 缺字段才阻断。"""

    def _v1(self, **kw):
        d = {k: v for k, v in BASE.items() if k != "schema_version"}
        d.update(kw)
        return d

    def test_history_without_schema_is_readonly(self):
        """缺 schema_version 的历史读数：只读提示，不许冒充新判词。"""
        r = SG.classify(self._v1(), self._v1(ratio_p95=3.232, absolute_p95_mm=11.14), CFG)
        self.assertEqual(r["verdict"], "LEGACY_READONLY")
        self.assertNotIn(r["verdict"], ("REGRESSION", "MEASUREMENT_SENSITIVE",
                                        "NO_CONFIRMED_REGRESSION"), "历史数据混进了新判词")
        self.assertEqual(r["legacy"], "FAIL", "历史旧结论必须仍可复现")

    def test_explicit_v1_is_readonly(self):
        r = SG.classify(self._v1(schema_version="v1"), self._v1(schema_version="v1"), CFG)
        self.assertEqual(r["verdict"], "LEGACY_READONLY")

    def test_v2_missing_meta_blocks(self):
        """v2 声称给了契约却没给口径字段 → INCOMPARABLE（正是用户要的「v2 才阻断」）。"""
        b = {k: v for k, v in BASE.items() if k != "rest_sha"}
        r = SG.classify(b, BASE, CFG)
        self.assertEqual(r["verdict"], "INCOMPARABLE")
        self.assertIn("rest_sha", " ".join(r["why"]))

    def test_v2_complete_is_judged(self):
        r = SG.classify(BASE, cur(ratio_p95=3.232, absolute_p95_mm=11.14), CFG)
        self.assertNotIn(r["verdict"], ("LEGACY_READONLY", "INCOMPARABLE"))

    def test_legacy_report_says_why(self):
        r = SG.classify(self._v1(), self._v1(), CFG)
        txt = SG.report(r)
        self.assertIn("只读提示", txt)
        self.assertIn("v1", txt)


class TestIncomparable(unittest.TestCase):
    """负控 5/6：baseline 不同、采样口径不同 → INCOMPARABLE，且不得被读成 PASS。"""

    def _why(self, b, c):
        r = SG.classify(b, c, CFG)
        self.assertEqual(r["verdict"], "INCOMPARABLE")
        self.assertTrue(r["why"])
        return " ".join(r["why"])

    def test_different_rest_basis(self):
        self.assertIn("rest_sha", self._why(BASE, cur(rest_sha="rest-cc")))

    def test_different_sample(self):
        self.assertIn("sample", self._why(BASE, cur(sample="vertex")))

    def test_different_stat(self):
        self.assertIn("stat", self._why(BASE, cur(stat="vertex_p95")))

    def test_different_edge_set(self):
        self.assertIn("edge_set_sha", self._why(BASE, cur(edge_set_sha="edges-zz")))

    def test_different_unit(self):
        self.assertIn("unit", self._why(BASE, cur(unit="cm")))

    def test_missing_field(self):
        b = {k: v for k, v in BASE.items() if k != "ratio_p95"}
        why = self._why(b, cur())
        self.assertIn("ratio_p95", why)


class TestConfigOutOfCode(unittest.TestCase):
    def test_missing_config_file_raises(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(SG.ConfigError):
                SG.load_config(Path(td) / "nope.json")

    def test_config_missing_key_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps({"abs_margin_mm": 0.3}), encoding="utf-8")
            with self.assertRaises(SG.ConfigError):
                SG.load_config(p)

    def test_config_non_numeric_raises(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps({"abs_margin_mm": "0.3", "ratio_margin": 1.02}),
                         encoding="utf-8")
            with self.assertRaises(SG.ConfigError):
                SG.load_config(p)

    def test_classify_rejects_incomplete_config(self):
        """绕过 load_config 直接传缺键 dict，也不许用代码默认值兜底。"""
        with self.assertRaises(SG.ConfigError):
            SG.classify(BASE, cur(), {"abs_margin_mm": 0.3})

    def test_repo_config_loads(self):
        cfg = SG.load_config()
        self.assertIn("abs_margin_mm", cfg)
        self.assertIn("evidence_domain", cfg, "配置里必须有证据域，否则阈值不可迁移也不可审计")


class TestLegacyAndReport(unittest.TestCase):
    def test_legacy_gate_reproducible(self):
        self.assertEqual(SG.legacy_ratio_verdict(1.60), "FAIL")
        self.assertEqual(SG.legacy_ratio_verdict(1.49), "PASS")
        r = SG.classify(BASE, cur(ratio_p95=3.232, absolute_p95_mm=11.14), CFG)
        self.assertEqual(r["legacy"], "FAIL", "旧口径必须仍复现出 FAIL，否则历史结论对不上")

    def test_report_shows_both_verdicts(self):
        r = SG.classify(BASE, cur(ratio_p95=3.232, absolute_p95_mm=11.14), CFG)
        txt = SG.report(r)
        self.assertIn("MEASUREMENT_SENSITIVE", txt)
        self.assertIn("旧 1.5× 比值门口径", txt)
        self.assertIn("FAIL", txt)

    def test_report_incomparable_says_why(self):
        r = SG.classify(BASE, cur(rest_sha="rest-cc"), CFG)
        txt = SG.report(r)
        self.assertIn("INCOMPARABLE", txt)
        self.assertIn("rest_sha", txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
