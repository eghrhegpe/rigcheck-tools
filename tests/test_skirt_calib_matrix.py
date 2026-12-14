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
        self.assertEqual(m["calibration_status"], A.INSUFFICIENT)
        self.assertIsNone(m["thresholds"]["max_delta_mm"])
        self.assertIsNone(m["thresholds"]["max_absolute_mm"])

    def test_each_asset_reference(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            ref = a["reference"]
            self.assertEqual(ref["source"], "undriven_pose")
            self.assertTrue(ref["consistent"], a["asset_id"])
            self.assertEqual(len(ref["frames"]), 2)
            self.assertEqual(len(a["cells"]), 18, "3 类别 × 3 档 × 2 侧")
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
            # 矩阵读数在 reports/（独立账仓，CI 只 clone 数据仓到 main/_rigcheck/reports，
            # 本步的单仓 checkout 里没有）——属 environmental，不是待办 temporary。
            self.skipTest("矩阵读数不在本次 checkout 里（reports/ 未检出）")
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        card2 = [a for a in m["assets"] if "card2" in a["asset_id"]][0]
        abd = [c for c in card2["cells"] if c["motion_family"] == "hip_abduction"]
        right = max(c["peak_mm"] for c in abd if c["direction"] == "right")
        left = max(c["peak_mm"] for c in abd if c["direction"] == "left")
        self.assertGreater(right, left + 10,
                           "card2 右向峰值应显著高于左向（实测 38.85 vs 19.63）：%s / %s" % (right, left))


import skirt_calib_audit as A  # noqa: E402
import skirt_protocol as P  # noqa: E402


class ProtocolAudit(unittest.TestCase):
    """P0：协议可追溯。角度不同 = protocol 不同，不许拼成一条曲线。"""

    def test_family_key_excludes_mesh(self):
        self.assertNotIn("mesh_fingerprint", P.FAMILY_KEYS,
                         "网格指纹进 family 会把 card1/card2 拆成两个体系，五件资产永远拼不成一组")
        self.assertIn("mesh_fingerprint", P.POSE_KEYS)

    def test_same_ruler_different_angle_is_not_identical(self):
        base = json.loads((HERE / "baselines" / "skirt_pen_miko.json").read_text(encoding="utf-8"))
        proto = _clone(base["protocol"])
        other = _clone(proto)
        other["parts"]["angle_deg"] = 35
        other["protocol_id"] = P.build(other["parts"])["protocol_id"]
        self.assertEqual(P.classify_pair(proto, proto), "IDENTICAL")
        self.assertEqual(P.classify_pair(proto, other), "SAME_FAMILY_DIFFERENT_POSE")

    def test_family_change_is_incomparable(self):
        base = json.loads((HERE / "baselines" / "skirt_pen_miko.json").read_text(encoding="utf-8"))
        a, b = _clone(base["protocol"]), _clone(base["protocol"])
        b["parts"]["drive_script_sha256"] = "0" * 64
        b["family_id"] = P.family_of(b["parts"])["family_id"]
        self.assertEqual(P.classify_pair(a, b), "INCOMPARABLE")

    def test_matrix_and_baseline_share_family(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        fams = {c["protocol_family_id"] for a in m["assets"] for c in a["cells"]}
        self.assertEqual(len(fams), 1, "同骨架同尺子，矩阵内只该有一个 family")

    def test_every_cell_carries_protocol(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            self.assertEqual(len(a["reference"]["protocol"]["protocol_id"]), 16)
            for c in a["cells"]:
                self.assertEqual(c["status"], "MEASURED")
                self.assertEqual(len(c["protocol_id"]), 16)
                self.assertIn("angle_deg", c["protocol"]["parts"])


class AssetIndependence(unittest.TestCase):
    """P1（第三轮口径）：几何不同 ≠ 来源独立。只有来源核验过才 INDEPENDENT。"""

    def setUp(self):
        self.reg = _clone(PLAN["registry"])
        self.base = {"asset_id": "new_asset",
                     "skeleton_signature": self.reg["target_skeleton"],
                     "file_sha256": "f" * 64, "mesh_fingerprint": "a" * 64,
                     "source_geometry_id": None, "provenance_status": "pending"}

    def _cls(self, a):
        return A.classify_asset_independence(a, self.reg)

    def test_new_geometry_without_provenance_is_only_distinct(self):
        geom, prov, _ = self._cls(_clone(self.base))
        self.assertEqual(geom, A.GEOMETRY_DISTINCT)
        self.assertEqual(prov, A.PROVENANCE_UNKNOWN,
                         "缺来源证据只能算几何不同，不许当独立资产计数")

    def test_null_source_id_blocks_provenance(self):
        a = _clone(self.base)
        a["provenance_status"] = "human_verified"
        a["provenance_evidence"] = {"kind": "generation_record"}
        geom, prov, why = self._cls(a)
        self.assertEqual(prov, A.PROVENANCE_UNKNOWN)
        self.assertIn("source_geometry_id", why)

    def test_verified_with_evidence_is_independent(self):
        a = _clone(self.base)
        a["source_geometry_id"] = "src_new"
        a["provenance_status"] = "human_verified"
        a["provenance_evidence"] = {"kind": "generation_record", "ref": "task:abc"}
        self.assertEqual(self._cls(a)[1], A.INDEPENDENT)

    def test_verified_without_evidence_rejected(self):
        a = _clone(self.base)
        a["source_geometry_id"] = "src_new"
        a["provenance_status"] = "human_verified"
        self.assertEqual(self._cls(a)[1], A.PROVENANCE_UNKNOWN)

    def test_same_file_is_duplicate(self):
        a = _clone(self.base)
        a["file_sha256"] = self.reg["assets"][0]["file_sha256"]
        self.assertEqual(self._cls(a)[0], A.SAME_FILE)

    def test_same_mesh_fingerprint_is_duplicate(self):
        a = _clone(self.base)
        a["mesh_fingerprint"] = self.reg["assets"][1]["mesh_fingerprint"]
        self.assertEqual(self._cls(a)[0], A.SAME_GEOMETRY)

    def test_declared_shared_source_is_derivative(self):
        self.reg["assets"][0]["source_geometry_id"] = "src_001"
        a = _clone(self.base)
        a["source_geometry_id"] = "src_001"
        self.assertEqual(self._cls(a)[0], A.SAME_DERIVATIVE)

    def test_missing_fingerprint_is_unknown(self):
        a = _clone(self.base)
        a["mesh_fingerprint"] = None
        self.assertEqual(self._cls(a)[0], A.UNKNOWN)

    def test_other_skeleton_rejected(self):
        a = _clone(self.base)
        a["skeleton_signature"] = "CharaKit|32|SkirtF/B/L/R"
        self.assertEqual(self._cls(a)[0], A.OTHER_SKELETON)

    def test_missing_blend_is_missing(self):
        a = _clone(self.base)
        a["exists"] = False
        self.assertEqual(self._cls(a)[0], A.MISSING)


class CellLabels(unittest.TestCase):
    """P3：标签两层、人判、不自动生成。"""

    GOOD = {"initial_fit": "acceptable", "animation_result": "needs_review",
            "review_status": "human_reviewed", "reason": "右向新增穿透需可视化复核"}

    def test_complete_label_passes(self):
        self.assertEqual(A.validate_cell_label(self.GOOD), [])

    def test_fit_and_animation_are_separate(self):
        bad = dict(self.GOOD)
        bad["initial_fit"] = "pass"          # 非法值
        self.assertTrue(A.validate_cell_label(bad))

    def test_auto_generated_label_rejected(self):
        bad = dict(self.GOOD, review_status="auto_from_measurement")
        self.assertTrue(any("human_reviewed" in e for e in A.validate_cell_label(bad)))

    def test_matrix_labels_are_empty_until_human(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            self.assertIsNone(a["quality_label"])
            self.assertTrue(all(c["quality_label"] is None for c in a["cells"]))
        audit = m["audit"]
        self.assertFalse(all(v["ok"] for v in audit["quality_label_coverage"].values()))
        self.assertEqual(audit["calibration_status"], A.INSUFFICIENT)


class ReadinessStateMachine(unittest.TestCase):
    def test_insufficient_when_assets_below_minimum(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        rep = A.assess_readiness(m, PLAN)
        self.assertEqual(rep["calibration_status"], A.INSUFFICIENT)
        self.assertEqual(rep["assets_sampled"], 0,
                         "第三轮裁决：来源未核验前，两件都不计入五件")
        self.assertEqual(rep["assets_geometry_distinct"], 2)
        self.assertEqual(rep["assets_provenance_unknown"], 2)
        self.assertLess(rep["assets_sampled"], rep["assets_required"])

    def test_counts_assets_not_frames(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        rep = A.assess_readiness(m, PLAN)
        self.assertEqual(rep["assets_geometry_distinct"],
                         sum(len(a["cells"]) for a in m["assets"]) // 18,
                         "几何覆盖按资产算，不许拿 12 个格子当 12 个样本")

    def test_calibrated_gate_with_bad_matrix_goes_review_required(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        self.assertEqual(A.assess_readiness(m, PLAN, gate_status=A.CALIBRATED)["calibration_status"],
                         A.REVIEW_REQUIRED)

    def test_reference_failure_blocks_readiness(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        bad = _clone(m)
        bad["assets"][0]["reference"]["consistent"] = False
        rep = A.assess_readiness(bad, PLAN)
        self.assertTrue(rep["reference_failures"])
        self.assertEqual(rep["calibration_status"], A.INSUFFICIENT)


class AsymmetryDiagnosticOnly(unittest.TestCase):
    def test_peaks_and_range_differ(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        card1 = [a for a in m["assets"] if "card2" not in a["asset_id"]][0]
        med = next(c for c in card1["cells"] if c["pose_class"] == "medium"
                   and c["direction"] == "left" and c["motion_family"] == "hip_abduction")
        self.assertEqual((med["peak_point_count"], med["max_point_count"]), (17, 106),
                         "峰值帧点数 ≠ 全段最大点数（f30 17 点 / f54 106 点）")
        self.assertNotEqual(med["max_point_count_frame"], med["peak_frame"])

    def test_asymmetry_is_labelled_diagnostic(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            for rows in a["asymmetry"].values():
                for row in rows:
                    self.assertEqual(row["status"], "DIAGNOSTIC_ONLY")
                    self.assertNotIn("threshold", row, "不对称只诊断，不进 PenGate")

    def test_uncertainty_fields_not_thresholds(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        self.assertIsNone(m["thresholds"]["max_delta_mm"])
        self.assertIsNone(m["thresholds"]["max_absolute_mm"])
        self.assertEqual(m["calibration_status"], A.INSUFFICIENT)


class PendingLabelIsLegal(unittest.TestCase):
    """pending 是合法状态：不许为了满足 schema 把空标签写成 human_reviewed。"""

    def test_pending_is_not_complete(self):
        pending = {"review_status": "pending", "initial_fit": None,
                   "animation_result": None, "reviewer": None, "reviewed_at": None}
        self.assertTrue(A.validate_cell_label(pending), "pending 不得通过完整性校验")

    def test_human_reviewed_with_empty_fields_rejected(self):
        fake = {"review_status": "human_reviewed", "initial_fit": None,
                "animation_result": None, "reviewer": None, "reviewed_at": None}
        self.assertTrue(A.validate_cell_label(fake), "空字段+human_reviewed 属于伪造审查")


class ProbeScope(unittest.TestCase):
    def test_scope_declared(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        sc = m["scope"]
        self.assertEqual(sc["motion_families"],
                         ["hip_flexion", "hip_abduction", "combined_motion"],
                         "2026-12-14 复查：旧矩阵的轴实际是外展；屈曲与外展组合另成一类")
        self.assertEqual(sc["excluded_motion_families"], ["hip_rotation", "walking_cycle"])
        self.assertEqual(sc["status_by_motion"]["hip_rotation"], "NOT_SAMPLED")
        self.assertEqual(sc["status_by_motion"]["hip_flexion"], "INSUFFICIENT_EVIDENCE")

    def test_per_motion_evidence_not_merged(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        ev = m["calibration_evidence"]
        self.assertEqual(ev["hip_flexion"]["status"], A.INSUFFICIENT)
        self.assertEqual(ev["hip_rotation"]["status"], "NOT_SAMPLED")
        self.assertEqual(ev["combined_motion"]["status"], A.INSUFFICIENT)
        self.assertEqual(ev["hip_flexion"]["assets"], [])

    def test_count_semantics_pinned(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            self.assertEqual(a["reference"]["protocol"]["parts"]["count_semantics"],
                             P.COUNT_SEMANTICS)
            for c in a["cells"]:
                self.assertEqual(c["protocol"]["parts"]["count_semantics"], P.COUNT_SEMANTICS)
        self.assertIn("count_semantics", P.FAMILY_KEYS,
                      "换计数对象/去重口径必须换 family")

    def test_max_depth_and_extent_separate(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        card1 = [a for a in m["assets"] if "card2" not in a["asset_id"]][0]
        med = next(c for c in card1["cells"] if c["pose_class"] == "medium"
                   and c["direction"] == "left" and c["motion_family"] == "hip_abduction")
        self.assertEqual(med["max_depth"]["frame"], 30)
        self.assertEqual(med["max_extent"]["frame"], 27)
        self.assertEqual(med["max_extent"]["point_count"], 106)


class EligibilityGate(unittest.TestCase):
    def test_current_assets_not_eligible(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        for a in m["assets"]:
            r = A.eligible_for_calibration(a, m)
            self.assertFalse(r["eligible"])
            self.assertFalse(r["checks"]["provenance_verified"])
            self.assertFalse(r["checks"]["quality_review_complete"])

    def test_fully_labelled_verified_asset_is_eligible(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        a = _clone(m["assets"][0])
        a["provenance_status"] = "human_verified"
        a["independence"] = A.INDEPENDENT
        a["quality_label"] = {"overall": "needs_review", "reviewer": "human"}
        for c in a["cells"]:
            c["quality_label"] = {"initial_fit": "acceptable", "animation_result": "needs_review",
                                  "review_status": "human_reviewed", "reviewer": "human",
                                  "reason": "占位：仅验资格逻辑"}
        r = A.eligible_for_calibration(a, m)
        self.assertTrue(r["eligible"], r["checks"])

    def test_protocol_incompatible_blocks(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        a = _clone(m["assets"][0])
        a["cells"][0]["protocol"] = _clone(a["cells"][0]["protocol"])
        a["cells"][0]["protocol"]["parts"]["drive_script_sha256"] = "0" * 64
        a["cells"][0]["protocol"]["family_id"] = P.family_of(a["cells"][0]["protocol"]["parts"])["family_id"]
        self.assertFalse(A.eligible_for_calibration(a, m)["checks"]["protocol_compatible"])


class ProvenanceRecord(unittest.TestCase):
    """P0 第三轮：card1/card2 来源关系核验记录必须与矩阵登记一致。"""

    def test_record_matches_matrix(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        rec = json.loads((HERE / "baselines" / "skirt_pen_provenance.json").read_text(encoding="utf-8"))
        for aid, v in rec["verdict"].items():
            asset = next(a for a in m["assets"] if a["asset_id"] == aid)
            self.assertEqual(asset["geometry_status"], v["geometry_status"])
            self.assertEqual(asset["provenance_status"], v["declared_provenance_status"])
            self.assertEqual(asset["independence"], v["evaluated_independence"])
            self.assertFalse(v["counts_toward_five"])
            self.assertFalse(v["counts_toward_five"] and asset["provenance_status"] == "human_verified")

    def test_card3_is_named_duplicate_not_source(self):
        rec = json.loads((HERE / "baselines" / "skirt_pen_provenance.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["sources"]["card1.glb"]["sha256"], rec["sources"]["card3.glb"]["sha256"],
                         "card3 与 card1 同哈希：文件名不能当来源证据")
        self.assertNotEqual(rec["sources"]["card1.glb"]["sha256"], rec["sources"]["card2.glb"]["sha256"])

    def test_upgrade_requires_evidence_not_geometry(self):
        rec = json.loads((HERE / "baselines" / "skirt_pen_provenance.json").read_text(encoding="utf-8"))
        self.assertTrue(rec["upgrade_conditions"])
        for bad in ("顶点坐标不同", "拓扑不同", "生成时间相近或不同", "文件名/路径不同（card3==card1 已证反例）"):
            self.assertIn(bad, rec["not_evidence"])


class MotionUsage(unittest.TestCase):
    """P3：采样范围由实际动画决定，不靠猜。"""

    def test_evidence_measured(self):
        rec = json.loads((HERE / "baselines" / "skirt_motion_usage.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(rec["max"]["max_flex_abs"], 50)
        self.assertGreaterEqual(rec["max"]["max_abduct_abs"], 20,
                                "实际动画外展 ≥20°：只采屈曲会漏掉真实运动")
        self.assertLess(rec["max"]["max_twist_abs"], 5, "内旋几乎不用：暂不优先")
        self.assertEqual(len(rec["clips"]), 3)

    def test_matrix_declares_scope_and_priority(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        sc = m["scope"]
        self.assertEqual(sc["usage_evidence"], "baselines/skirt_motion_usage.json")
        self.assertEqual(sc["priority"]["hip_abduction"], "COVERED_20_35_50")
        self.assertEqual(sc["priority"]["combined_motion"], "COVERED_20_10__35_20__50_27")
        self.assertEqual(sc["priority"]["hip_rotation"], "LOW_NOT_SAMPLED")
        ev = m["calibration_evidence"]
        self.assertEqual(ev["hip_abduction"]["observed_max_deg"], 27.7)
        self.assertEqual(ev["hip_abduction"]["status"], A.INSUFFICIENT)
        self.assertEqual(ev["hip_flexion"]["status"], A.INSUFFICIENT)

    def test_no_threshold_leaks_from_motion(self):
        m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        self.assertIsNone(m["thresholds"]["max_delta_mm"])
        self.assertNotIn("threshold", json.dumps(m["scope"], ensure_ascii=False))


class MotionFamilyIsNotInterchangeable(unittest.TestCase):
    """2026-12-14 复查：旧矩阵的 20/35/50 实际绕 world_y = 外展，标签错写成屈曲。

    这条钉子守住三件事：
    1. 两个轴必须产生不同 protocol_id（读数不许跨轴比较）；
    2. 外展格必须逐项复现历史读数（证明识别没错，证据没被洗）；
    3. 屈曲侧存在更大的极端值，旧结论「最差 40mm」是被单轴采样骗出来的。
    """

    def setUp(self):
        self.m = json.loads(MATRIX_P.read_text(encoding="utf-8"))

    def _cells(self, fam, asset=None):
        out = []
        for a in self.m["assets"]:
            if asset and a["asset_id"] != asset:
                continue
            out += [c for c in a["cells"] if c["motion_family"] == fam]
        return out

    def test_axes_have_disjoint_protocols(self):
        flex = {c["protocol_id"] for c in self._cells("hip_flexion")}
        abd = {c["protocol_id"] for c in self._cells("hip_abduction")}
        self.assertEqual(len(flex), 12)
        self.assertEqual(len(abd), 12)
        self.assertEqual(flex & abd, set(), "同角度不同轴必须是不同 protocol")
        for c in self._cells("hip_flexion"):
            self.assertEqual(c["axis"], "lat")
        for c in self._cells("hip_abduction"):
            self.assertEqual(c["axis"], "world_y")

    def test_abduction_reproduces_history(self):
        """外展格必须与 2026-12-14 首轮读数逐项一致（否则是测量口径变了，不是发现新事实）。"""
        hist = {
            ("mi", "l"): 20.366, ("mi", "r"): 10.592, ("me", "l"): 23.525,
            ("me", "r"): 19.627, ("se", "l"): 21.315, ("se", "r"): 19.025,
        }
        card1 = self._cells("hip_abduction", "miko_full_body_skirt")
        got = {(c["pose_class"][:2], c["direction"][0]): c["peak_mm"] for c in card1}
        for k, v in hist.items():
            self.assertAlmostEqual(got[k], v, places=3, msg="外展 %s 与历史读数不符" % (k,))

    def test_flexion_differs_from_abduction(self):
        flex = self._cells("hip_flexion", "miko_full_body_skirt")
        abd = self._cells("hip_abduction", "miko_full_body_skirt")
        gf = {(c["pose_class"], c["direction"]): c["peak_mm"] for c in flex}
        ga = {(c["pose_class"], c["direction"]): c["peak_mm"] for c in abd}
        diffs = [abs(gf[k] - ga[k]) for k in gf]
        self.assertGreater(max(diffs), 2.0, "同角度换轴应当产生明显不同的读数")

    def test_flexion_holds_the_real_extremum(self):
        self.m and None
        card2 = self._cells("hip_flexion", "miko_card2_full_body_skirt")
        worst = max(card2, key=lambda c: c["peak_mm"])
        self.assertEqual((worst["pose_class"], worst["direction"]), ("severe", "right"))
        self.assertGreater(worst["peak_mm"], 80, "屈曲 severe 右向实测 89.067mm，远高于外展最高 40.06mm")
        abd_max = max(c["peak_mm"] for c in self._cells("hip_abduction"))
        self.assertGreater(worst["peak_mm"], abd_max * 2,
                           "只看外展会低估最坏情况一倍以上")

    def test_asymmetry_sign_depends_on_family(self):
        card1 = [a for a in self.m["assets"] if "card2" not in a["asset_id"]][0]
        abd_mild = next(r for r in card1["asymmetry"]["hip_abduction"] if r["pose_class"] == "mild")
        flex_mild = next(r for r in card1["asymmetry"]["hip_flexion"] if r["pose_class"] == "mild")
        self.assertLess(abd_mild["delta_difference_mm"], 0, "外展：左向更差")
        self.assertGreater(flex_mild["delta_difference_mm"], 0, "屈曲：右向更差（方向相反的结论）")

    def test_per_family_status_not_merged(self):
        ev = self.m["calibration_evidence"]
        self.assertEqual(ev["hip_flexion"]["status"], A.INSUFFICIENT)
        self.assertEqual(ev["hip_abduction"]["status"], A.INSUFFICIENT)
        self.assertEqual(ev["combined_motion"]["status"], A.INSUFFICIENT)
        self.assertIsNone(self.m["thresholds"]["max_delta_mm"])


class LocalizationMatchesMatrix(unittest.TestCase):
    """定位记录必须与矩阵读数对得上；深度与范围反向的事实要被钉住。"""

    def setUp(self):
        self.m = json.loads(MATRIX_P.read_text(encoding="utf-8"))
        self.loc = json.loads((HERE / "baselines" / "skirt_pen_localization.json").read_text(encoding="utf-8"))

    def test_peak_matches_matrix(self):
        for case in self.loc["cases"]:
            asset = next(a for a in self.m["assets"] if a["asset_id"] == case["asset"])
            cell = next(c for c in asset["cells"]
                        if c["motion_family"] == case["motion_family"]
                        and c["pose_class"] == case["pose"]
                        and c["direction"] == case["direction"])
            self.assertAlmostEqual(cell["peak_mm"], case["max_mm"], places=2)
            self.assertEqual(cell["peak_frame"], case["frame"])

    def test_extremum_sits_below_the_hips(self):
        sev = next(c for c in self.loc["cases"] if c["pose"] == "severe" and c["motion_family"] == "hip_flexion")
        self.assertGreater(sev["below_hip_mm"], 250,
                           "89mm 的位置在髋下 291mm：是裙摆下段被小腿穿过，不是腰部贴合")

    def test_depth_and_extent_run_opposite(self):
        sev = next(c for c in self.loc["cases"] if c["pose"] == "severe" and c["motion_family"] == "hip_flexion")
        med = next(c for c in self.loc["cases"] if c["pose"] == "medium" and c["motion_family"] == "hip_flexion")
        self.assertGreater(sev["max_mm"], med["max_mm"] * 2)
        self.assertGreater(med["points_over_10mm"], sev["points_over_10mm"] * 2,
                           "角度加大是点变深面变窄：单一 max_points 阈值覆盖不了两种形态")

    def test_localization_makes_no_quality_claim(self):
        self.assertIn("不判定", " ".join(self.loc["conclusion"]))
        for c in self.loc["cases"]:
            self.assertNotIn("acceptable", json.dumps(c, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
