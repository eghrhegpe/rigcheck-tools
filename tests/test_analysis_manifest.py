# -*- coding: utf-8 -*-
import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.asset import analysis_manifest as AM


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


    def test_verify_rejects_modified_summary_missing_obj_and_incomplete_candidate(self):
        sp, bp, d = _fixture()
        obj = os.path.join(d, "mesh.obj")
        with open(obj, "w", encoding="utf-8") as f:
            f.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        m = AM.build(sp, bp, obj=obj)
        self.assertTrue(AM.verify(m)["ok"])
        # 原始 summary 被改：哈希变化必须拦住
        s = json.load(open(sp, encoding="utf-8"))
        s["buried_w"]["visibility_gt"]["5"]["visible"] = 1
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        r = AM.verify(m)
        self.assertFalse(r["ok"])
        self.assertTrue(any("summary" in x for x in r["issues"]), r["issues"])
        # 原始 OBJ 被删：缺失也必须拦住，不是静默跳过
        m2 = AM.build(os.path.join(d, "true_depth_summary.json"), bp)
        m2["files"]["obj"] = obj
        m2["sources"]["obj_sha16"] = "deadbeef"
        os.remove(obj)
        r2 = AM.verify(m2)
        self.assertFalse(r2["ok"])
        self.assertTrue(any("obj" in x and "缺失" in x for x in r2["issues"]), r2["issues"])
        # 候选集完整性信息缺失必须拒绝
        m3 = AM.build(sp, bp)
        m3.pop("candidate_generation")
        r3 = AM.verify(m3)
        self.assertFalse(r3["ok"])
        self.assertTrue(any("candidate_generation" in x for x in r3["issues"]), r3["issues"])

    def test_verify_recomputes_counts_from_csv_not_manifest_summary(self):
        sp, bp, d = _fixture()
        s = json.load(open(sp, encoding="utf-8"))
        # summary 声称 2 可见；CSV 实际 1 可见 + 1 隐藏 + 1 无法判定
        s["buried_w"]["visibility_gt"]["5"]["visible"] = 2
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        rows = [
            dict(vertex="1", source_part="0", target_shell="2", dist_mm="10.0", vis_frac="0.3", boundary_mm="30.0", visibility_status="sampled_visible"),
            dict(vertex="2", source_part="1", target_shell="2", dist_mm="8.0", vis_frac="0.2", boundary_mm="5.0", visibility_status="sampled_hidden"),
            dict(vertex="3", source_part="0", target_shell="4", dist_mm="7.0", vis_frac="0.0", boundary_mm="40.0", visibility_status=""),
        ]
        with open(bp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        m = AM.build(sp, bp)
        self.assertEqual((1, 1, 1), (m["visible_vertices"], m["hidden_vertices"], m["undetermined_vertices"]))
        r = AM.verify(m)
        self.assertFalse(r["ok"])
        self.assertTrue(any("summary visibility_gt" in x for x in r["issues"]), r["issues"])

    def test_verify_unique_vertex_count_and_duplicate_pair(self):
        sp, bp, d = _fixture()
        rows = [
            dict(vertex="1", source_part="0", target_shell="2", dist_mm="10.0", vis_frac="0.3", boundary_mm="30.0", visibility_status="sampled_visible", vis_dirs="19"),
            dict(vertex="2", source_part="1", target_shell="2", dist_mm="8.0", vis_frac="0.2", boundary_mm="5.0", visibility_status="sampled_visible", vis_dirs="13"),
            dict(vertex="3", source_part="0", target_shell="4", dist_mm="7.0", vis_frac="0.0", boundary_mm="40.0", visibility_status="sampled_hidden", vis_dirs="0"),
        ]
        # 同一顶点埋入两个不同壳：按生产口径是两条合法 (vertex,shell) 记录，但唯一顶点只剩 2
        rows.append(dict(vertex="1", source_part="0", target_shell="5", dist_mm="6.5", vis_frac="0.25", boundary_mm="30.0", visibility_status="sampled_visible", vis_dirs="16"))
        with open(bp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        s = json.load(open(sp, encoding="utf-8"))
        s["buried_w"]["gt"]["5"] = 4
        s["buried_w"]["visibility_gt"]["5"].update(total=4, visible=3, strong=3, strong_exposed=2)
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        m = AM.build(sp, bp)
        self.assertEqual(4, m["buried_vertices"])
        self.assertEqual(3, m["unique_buried_vertices"])
        self.assertTrue(AM.verify(m)["ok"], AM.verify(m)["issues"])
        # 重复 (vertex,target_shell) 行必须拦住
        rows.append(dict(rows[0]))
        with open(bp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        s["buried_w"]["gt"]["5"] = 5
        s["buried_w"]["visibility_gt"]["5"].update(total=5, visible=4, strong=4, strong_exposed=3)
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        m2 = AM.build(sp, bp)
        r2 = AM.verify(m2)
        self.assertFalse(r2["ok"])
        self.assertTrue(any("重复" in x for x in r2["issues"]), r2["issues"])

    def test_verify_report_requires_context_labels(self):
        sp, bp, d = _fixture()
        m = AM.build(sp, bp)
        # 无关数字串（恰好含 3/2/1）不能算报告有现行读数
        r = AM.verify(m, "版本 123，结果 2-1=1，无关 3")
        self.assertFalse(r["ok"])
        self.assertTrue(any("埋点" in x for x in r["issues"]), r["issues"])
        self.assertTrue(AM.verify(m, "埋点 3 个，可见 2，隐藏 1")["ok"])


if __name__ == "__main__":
    unittest.main()
