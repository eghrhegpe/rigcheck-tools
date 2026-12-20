"""Evidence-based recommendations from paired bake readings."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench_round2_b import build_pair_table


def reading(ao, curv):
    return {"ao_black_pct": ao, "curv_missed_pct": curv}


class BakePairRecommendationTest(unittest.TestCase):
    def check(self, cases):
        for label, (b0, b1, b2, b3), expected in cases:
            with self.subTest(case=label):
                self.assertEqual(build_pair_table.recommend(b0, b1, b2, b3), expected)

    def test_valid_readings_keep_route_order_and_thresholds(self):
        self.check([
            ("B1 takes priority with real zero curvature",
             (reading(1, 5), reading(5, 0), reading(1, 3), reading(1, 0)), "B1"),
            ("B1 inclusive thresholds",
             (reading(1, 5), reading(5, 2), reading(1, 3), reading(1, 0)), "B1"),
            ("B3 real zero curvature and inclusive AO target",
             (reading(2, 5), reading(6, 0), reading(2, 3), reading(2, 0)), "B3"),
            ("B3 improvement below threshold",
             (reading(1, 5), reading(6, 0), reading(1, 3), reading(1, 2.75)), "B2"),
            ("B3 improvement at threshold",
             (reading(1, 5), reading(6, 0), reading(1, 0.3), reading(1, 0)), "B3"),
            ("zero B0 AO still uses floor",
             (reading(0, 5), {}, reading(1, 0), reading(1.01, 0)), "B2"),
        ])

    def test_no_finite_b0_ao_means_no_recommendation(self):
        self.check([
            ("missing B0 field", ({}, reading(1, 0), reading(1, 0), {}), "UNVERIFIED"),
            ("null B0 AO", (reading(None, 5), reading(1, 0), reading(1, 0), {}), "UNVERIFIED"),
            ("NaN B0 AO", (reading(float("nan"), 5), reading(1, 0), reading(1, 0), {}), "UNVERIFIED"),
            ("infinite B0 AO", (reading(float("inf"), 5), reading(1, 0), reading(1, 0), {}), "UNVERIFIED"),
        ])

    def test_missing_or_nonfinite_candidate_metrics_are_not_zero(self):
        base = reading(1, 5)
        b2 = reading(1, 3)
        self.check([
            ("missing B1 curvature falls through to valid B3",
             (base, {"ao_black_pct": 1}, b2, reading(1, 0)), "B3"),
            ("NaN B1 AO falls through to valid B2",
             (base, reading(float("nan"), 0), b2, {}), "B2"),
            ("missing B3 curvature falls through to valid B2",
             (base, {}, b2, {"ao_black_pct": 1}), "B2"),
            ("negative infinite B3 curvature is not an improvement",
             (base, {}, b2, reading(1, -float("inf"))), "B2"),
            ("B3 cannot prove a gain against absent B2 curvature",
             (base, {}, {"ao_black_pct": 1}, reading(1, 0)), "UNVERIFIED"),
            ("B3 can prove gain even if B2 misses its own AO target",
             (base, {}, reading(2, 3), reading(1, 0)), "B3"),
            ("B3 missing AO cannot prove target",
             (base, {}, b2, {"curv_missed_pct": 0}), "B2"),
        ])

    def test_reports_preserve_real_zero_and_allow_absent_routes(self):
        readings = {
            "valid": {"B0": reading(1, 0.5), "B2": reading(1, 0)},
            "partial": {"B0": reading(1, 0.5), "B1": reading(1, None)},
            "invalid": {"B0": reading(float("inf"), 0.5),
                        "B3": reading(float("nan"), 0)},
        }
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            for name, value in (("pair_readings.json", readings),
                                ("bake_full_runs.json", {"valid": None}),
                                ("bake_full_tight_runs.json", {})):
                (data / name).write_text(json.dumps(value), encoding="utf-8")
            with patch.object(build_pair_table, "DATA", tmp), patch.multiple(
                build_pair_table.common, FULL=tmp, load_assets=lambda: {},
                black_assets=lambda: list(readings),
            ):
                build_pair_table.main()
                summary = json.loads((data / "pair_summary.json").read_text(encoding="utf-8"))
                with (data / "pair_b0_b3.csv").open(encoding="utf-8") as stream:
                    rows = {row["asset"]: row for row in csv.DictReader(stream)}
        assets = summary["per_asset"]
        self.assertEqual({k: v["recommend"] for k, v in assets.items()},
                         {"valid": "B2", "partial": "UNVERIFIED", "invalid": "UNVERIFIED"})
        self.assertIsNone(assets["invalid"]["ao_target"])
        self.assertIsNone(assets["invalid"]["B3_ao_black"])
        self.assertEqual(summary["paired_vs_B0"]["ao_black_pct"]["B3"]["n"], 0)
        self.assertEqual(rows["invalid"]["B0_ao_black_pct"], "")
        self.assertEqual(float(rows["valid"]["B2_curv_missed_pct"]), 0.0)

    def test_b2_must_prove_its_own_ao_and_curvature(self):
        self.check([
            (str(candidate), (reading(1, 5), {}, candidate, {}), "UNVERIFIED")
            for candidate in ({}, reading(1.01, 0), reading(float("nan"), 0),
                              reading(1, float("nan")), reading(1, float("inf")),
                              {"ao_black_pct": 1}, {"curv_missed_pct": 0})
        ])


if __name__ == "__main__":
    unittest.main()
