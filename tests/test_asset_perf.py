"""asset_perf.decide 的纯函数测试：判据只认「尺度归一 + 跟手 + 结构」三层，别被单点数字骗。"""
import copy
import unittest

from tools.asset.asset_perf import decide, scale_gate


def mk(seam=None, ratio=None, footw=None, knee=30.0, verdict="OK", ns_ratio=None, ns_max=None,
       bins=None):
    seam = seam or {"seam25": (1.1, 1.1), "seam30": (1.3, 1.3), "seam40": (1.5, 1.5)}
    ratio = ratio or (1.0, 1.0)
    footw = footw or (1.0, 1.0)
    rec = {"file": "x.blend", "scales": {}, "worst": {}, "ankle": {}}
    for tag, (l, r) in seam.items():
        rec["scales"][tag] = {"mm": float(tag[4:]), "verdict": verdict,
                              "sides": {s: {"abs_max_mm": v, "abs_p99_mm": v * .3, "ratio": rr,
                                            "foot_max_w": fw, "knee_deg": knee, "foot_verts": 300}
                                        for s, v, rr, fw in zip(("L", "R"), (l, r), ratio, footw)}}
    rec["scales"]["nostretch40"] = {"mm": 40.0, "verdict": "OK", "sides": {
        s: {"abs_max_mm": ns_max if ns_max is not None else (seam["seam40"][i]),
            "ratio": (ns_ratio if ns_ratio is not None else .8), "foot_max_w": 1.0, "knee_deg": 30.0}
        for i, s in enumerate(("L", "R"))}}
    bset = bins or {"claim": {"n": 1, "max": seam["seam40"][0]},
                    "ankle_up": {"n": 0, "max": 0}, "calf_low": {"n": 0, "max": 0},
                    "calf_up": {"n": 0, "max": 0}}
    for s in ("L", "R"):
        rec["worst"][s] = {"bins": copy.deepcopy(bset),
                           "peak_bin": max(bset, key=lambda b: bset[b]["max"])}
    return rec


class T(unittest.TestCase):
    def test_scale_gate(self):
        self.assertAlmostEqual(scale_gate(25), 3.69 * 25 / 40 * 1.05, places=4)
        self.assertLess(scale_gate(25), 3.69)

    def test_green(self):
        r = decide(mk(), fast=False)
        self.assertEqual((r["verdict"], r["exit_code"]), ("PASS_STRICT", 0))

    def test_norm_hard_fails_even_when_40mm_fine(self):
        # 25mm 给 2.6（超 2.42 归一门槛），40mm 只有 1.5 → 必须 FAIL_SEAM，不能因为 40mm 小而放行
        r = decide(mk(seam={"seam25": (2.6, 1.0), "seam30": (1.3, 1.3), "seam40": (1.5, 1.5)}), fast=False)
        self.assertEqual(r["verdict"], "FAIL_SEAM")
        self.assertTrue(any(w.startswith("NORM_HARD") for w in r["warnings"]))

    def test_over_drive_is_reach_not_seam(self):
        r = decide(mk(ratio=(1.07, .99)), fast=False)
        self.assertEqual(r["verdict"], "CONDITIONAL_REACH")
        self.assertEqual(r["seam40_worst"], 1.5)

    def test_under_reach_alone_is_not_flagged(self):
        # 正常骨架在 40mm 关拉伸达不到是族属性，不该进 verdict
        r = decide(mk(ns_ratio=.78), fast=False)
        self.assertEqual(r["verdict"], "PASS_STRICT")

    def test_reach_limit_warns(self):
        r = decide(mk(ns_ratio=.70), fast=False)
        self.assertTrue(any(w.startswith("REACH_LIMIT") for w in r["warnings"]))
        self.assertEqual(r["verdict"], "PASS")

    def test_no_switch_skips(self):
        r = decide(mk(verdict="NO_SWITCH"), fast=False)
        self.assertEqual((r["verdict"], r["exit_code"]), ("SKIP_NO_SWITCH", 3))

    def test_knee_stiff_is_struct(self):
        r = decide(mk(knee=2.0), fast=False)
        self.assertEqual(r["verdict"], "FAIL_STRUCT")

    def test_foot_thin_warns(self):
        r = decide(mk(footw=(0.6, 1.0)), fast=False)
        self.assertTrue(any(w.startswith("FOOT_THIN") for w in r["warnings"]))
        self.assertEqual(r["verdict"], "PASS")

    def test_stretch_coupled_warns(self):
        r = decide(mk(ns_max=6.0), fast=False)
        self.assertTrue(any(w.startswith("STRETCH_COUPLED") for w in r["warnings"]))

    def test_peak_migration_warns(self):
        bins = {"claim": {"n": 0, "max": 0}, "ankle_up": {"n": 5, "max": 3.2},
                "calf_low": {"n": 0, "max": 0}, "calf_up": {"n": 0, "max": 0}}
        r = decide(mk(bins=bins), fast=False)
        self.assertTrue(any(w.startswith("PEAK_AT_ANKLE_UP") for w in r["warnings"]))
        self.assertEqual(r["verdict"], "PASS")

    def test_decide_is_pure(self):
        rec = mk()
        a = decide(copy.deepcopy(rec), fast=False)
        b = decide(copy.deepcopy(rec), fast=False)
        self.assertEqual((a["verdict"], a["exit_code"]), (b["verdict"], b["exit_code"]))




class TSparse(unittest.TestCase):
    """低密度长边：mm 口径被放大，但应变只有 7% —— 不能当权重缺陷。"""

    def _rec(self, mm, l0, strain):
        rec = mk(seam={"seam25": (1.1, 1.1), "seam30": (1.3, 1.3), "seam40": (mm, mm)})
        for s in ("L", "R"):
            rec["worst"][s].update({"worst_mm": mm, "worst_l0_mm": l0, "worst_strain": strain})
        return rec

    def test_long_edge_is_not_seam_failure(self):
        r = decide(self._rec(3.28, 47.5, 0.069), fast=False)
        self.assertEqual(r["verdict"], "PASS")
        self.assertTrue(any(w.startswith("TOPO_SPARSE") for w in r["warnings"]))

    def test_short_edge_stays_failure(self):
        r = decide(self._rec(3.9, 10.7, 0.36), fast=False)
        self.assertEqual(r["verdict"], "FAIL_SEAM")
        self.assertFalse(any(w.startswith("TOPO_SPARSE") for w in r["warnings"]))

    def test_mixed_sides_still_fail(self):
        rec = self._rec(3.28, 47.5, 0.069)
        rec["scales"]["seam40"]["sides"]["R"]["abs_max_mm"] = 3.9
        rec["worst"]["R"].update({"worst_l0_mm": 10.0, "worst_strain": 0.39})
        r = decide(rec, fast=False)
        self.assertEqual(r["verdict"], "FAIL_SEAM")


if __name__ == "__main__":
    unittest.main()
