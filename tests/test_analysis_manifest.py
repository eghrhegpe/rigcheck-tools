# -*- coding: utf-8 -*-
import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analysis_manifest as AM


def _fixture():
    d = tempfile.mkdtemp(prefix="man_")
    rows = [
        dict(vertex="1", source_part="0", target_shell="2", dist_mm="10.0", vis_frac="0.3", boundary_mm="30.0", visibility_status="sampled_visible", vis_dirs="19"),
        dict(vertex="2", source_part="1", target_shell="2", dist_mm="8.0", vis_frac="0.2", boundary_mm="5.0", visibility_status="sampled_visible", vis_dirs="13"),
        dict(vertex="3", source_part="0", target_shell="4", dist_mm="7.0", vis_frac="0.0", boundary_mm="40.0", visibility_status="sampled_hidden", vis_dirs="0"),
    ]
    bp = os.path.join(d, "buried_vertices.csv")
    with open(bp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    s = dict(tool="selfint_true_depth", rev="x", src_sha16="abc", candidate_mode="all_cross",
             thresholds=[5.0, 13.0], candidate_generation=dict(mode="all_cross", complete=True),
             invariants=dict(ok=True),
             buried_w=dict(gt={"5": 3, "13": 0}, max_mm=10.0, rows_n=3,
                           visibility_cfg=dict(dirs=64, boundary_near_mm=20.0),
                           visibility_gt={"5": dict(total=3, visible=2, hidden=1, undetermined=0, strong=2, strong_exposed=1),
                                          "13": dict(total=0, visible=0, hidden=0, undetermined=0, strong=0, strong_exposed=0)}))
    sp = os.path.join(d, "true_depth_summary.json")
    json.dump(s, open(sp, "w", encoding="utf-8"))
    return sp, bp, d


class T(unittest.TestCase):
    def test_build_and_verify_ok(self):
        sp, bp, d = _fixture()
        m = AM.build(sp, bp, extra={"dataset": "tripokaka_v3"})
        self.assertEqual(3, m["buried_vertices"]); self.assertEqual(2, m["visible_vertices"])
        self.assertEqual(1, m["hidden_vertices"]); self.assertEqual(2, m["strong_exterior_vertices"])
        self.assertEqual(1, m["trusted_strong_exterior_vertices"])
        self.assertEqual([1], [x["vertex"] for x in m["trusted_strong_vertices"]], "近边界 5mm 的强外露不算可信")
        r = AM.verify(m); self.assertTrue(r["ok"], r["issues"])

    def test_verify_catches_prefilter_and_bad_conservation(self):
        sp, bp, d = _fixture()
        m = AM.build(sp, bp)
        m["candidate_mode"] = "old_gt_line"; m["candidate_generation"]["complete"] = False
        m["visible_vertices"] = 99
        r = AM.verify(m)
        self.assertFalse(r["ok"])
        self.assertTrue(any("all_cross" in x for x in r["issues"]))
        self.assertTrue(any("!= buried" in x for x in r["issues"]))

    def test_verify_report_text_and_stale_hash(self):
        sp, bp, d = _fixture()
        m = AM.build(sp, bp)
        self.assertTrue(AM.verify(m, "埋点 3 个，可见 2，隐藏 1")["ok"])
        r = AM.verify(m, "旧口径 409/24")
        self.assertFalse(r["ok"])
        m["sources"]["buried_csv_sha16"] = "deadbeef"
        r2 = AM.verify(m)
        self.assertTrue(any("哈希变化" in x for x in r2["issues"]))


if __name__ == "__main__":
    unittest.main()
