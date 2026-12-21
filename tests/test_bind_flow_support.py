# -*- coding: utf-8 -*-
"""test_bind_flow_support.py — bind_flow 阶段生命周期纯逻辑（不跑 bpy）。

2026-12-19（锐评整改 P0）：
  - 复用 work 目录时，不许把上一次运行残留的 03_audit.json / 04_gate.json 当本次读数；
  - 自愈阶段换产物文件名（不覆盖 02_reheat.blend），旧阶段 manifest sha 才可复现；
  - 最终 old_rc 的聚合抽成纯函数，闸门/审计/视图三者优先级可单测。
"""
import os
import sys
import tempfile
import unittest
import contextlib
import io
import hashlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bind import bind_flow_support as fs


class TestRunReport(unittest.TestCase):
    def test_stale_report_is_not_returned(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "03_audit.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"verdict": "OK", "stale": true}')

        def fn(args):
            return 4           # 这次没写报告（例如崩在写之前）

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc, doc = fs.run_report(fn, ["--", "--out", p], p)
        self.assertEqual(rc, 4)
        self.assertIsNone(doc, "读到了上一次运行残留的报告")
        self.assertIn("[WARN][PARSER]", buf.getvalue())

    def test_fresh_report_is_returned(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "03_audit.json")

        def fn(args):
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"verdict": "OK", "fresh": true}')
            return 0

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc, doc = fs.run_report(fn, [], p)
        self.assertEqual(rc, 0)
        self.assertEqual(doc, {"verdict": "OK", "fresh": True})
        self.assertEqual(buf.getvalue(), "")

    def test_broken_json_yields_none_with_warning(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "04_gate.json")

        def fn(args):
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"verdict": ')
            return 0

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc, doc = fs.run_report(fn, [], p)
        self.assertIsNone(doc)
        self.assertIn("[WARN][PARSER]", buf.getvalue())

    def test_ok_rc_with_missing_report_is_flagged(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "04_gate.json")
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc, doc = fs.run_report(lambda a: 0, [], p)
            ec = fs.report_rc(rc, doc)
        self.assertEqual(ec, 4, "rc=0 但报告没写出来不许当成功")


class TestOldRc(unittest.TestCase):
    def test_all_ok(self):
        self.assertEqual(fs.old_rc_of(0, 0, True, 0), 0)

    def test_gate_first(self):
        self.assertEqual(fs.old_rc_of(0, 4, False, 1), 4)

    def test_audit_second(self):
        self.assertEqual(fs.old_rc_of(1, 0, True, 0), 3)

    def test_views_fail_when_enabled(self):
        self.assertEqual(fs.old_rc_of(0, 0, True, 3), 3)

    def test_views_ignored_when_disabled(self):
        self.assertEqual(fs.old_rc_of(0, 0, False, 3), 0)


class TestVersionedPath(unittest.TestCase):
    def test_distinct_from_base(self):
        base = "/w/02_reheat.blend"
        self.assertEqual(fs.versioned_path(base, "rigid"), "/w/02_reheat_rigid.blend")
        self.assertNotEqual(fs.versioned_path(base, "rigid"), base)


class TestFullDigest(unittest.TestCase):
    def test_file_sha256_is_full_64_hex(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"bind-flow-p0")
            f.flush()
            got = fs.file_sha256(f.name)
            self.assertEqual(len(got), 64)
            self.assertEqual(got, hashlib.sha256(b"bind-flow-p0").hexdigest())

    def test_bind_flow_no_longer_aliases_short_fingerprint(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "bind", "bind_flow.py"), encoding="utf-8").read()
        self.assertNotIn("sha16_file", src)
        self.assertIn("sha256_file as _sha256", src)


class TestGateCliArgs(unittest.TestCase):
    def test_gate_cli_forwards_coverage_and_mode_options(self):
        o = {"deform-bones": "wide", "deform-x": "-60,60,60", "limit-skin": "2.5",
             "torso-bones": "DEF-spine.005", "chain-mode": "fail", "finger-mode": "fail",
             "tags": "Matsuri", "json": "should-not-leak", "quiet": "1"}
        args = fs.gate_cli_args(o, "/w/04_gate.json")
        self.assertEqual(args[:4], ["--", "--json", "/w/04_gate.json", "--quiet"])
        for k, v in (("deform-bones", "wide"), ("deform-x", "-60,60,60"),
                     ("limit-skin", "2.5"), ("torso-bones", "DEF-spine.005"),
                     ("chain-mode", "fail"), ("finger-mode", "fail"), ("tags", "Matsuri")):
            self.assertIn("--" + k, args)
            self.assertEqual(args[args.index("--" + k) + 1], v)
        self.assertNotIn("should-not-leak", args)

    def test_gate_cli_legacy_options_still_forwarded(self):
        args = fs.gate_cli_args({"max-share": "0.4", "rigid-part-min": "8"}, "/w/g.json")
        self.assertIn("--max-share", args)
        self.assertIn("--rigid-part-min", args)

    def test_gate_cli_omits_unset_empty_values(self):
        args = fs.gate_cli_args({"deform-bones": "", "max-owner": None}, "/w/g.json")
        self.assertNotIn("--deform-bones", args)
        self.assertNotIn("--max-owner", args)

    def test_gate_cli_forwards_g6_shadow_options(self):
        args = fs.gate_cli_args(
            {"g6-shadow-refine": "36", "g6-shadow-mode": "sobol"}, "/w/g.json")
        self.assertIn("--g6-shadow-refine", args)
        self.assertIn("--g6-shadow-mode", args)
        self.assertEqual(args[args.index("--g6-shadow-refine") + 1], "36")
        self.assertEqual(args[args.index("--g6-shadow-mode") + 1], "sobol")


class TestP1Convergence(unittest.TestCase):
    def test_copy_source_snapshot_creates_00_src(self):
        d = tempfile.mkdtemp()
        src = os.path.join(d, "src.blend")
        with open(src, "wb") as f:
            f.write(b"SOURCE-BYTES")
        work = os.path.join(d, "work")
        got = fs.copy_source_snapshot(src, work)
        self.assertEqual(got, os.path.join(work, "00_src.blend"))
        with open(got, "rb") as f:
            self.assertEqual(f.read(), b"SOURCE-BYTES")
        with open(src, "wb") as f:
            f.write(b"SOURCE-BYTES-2")
        fs.copy_source_snapshot(src, work)
        with open(got, "rb") as f:
            self.assertEqual(f.read(), b"SOURCE-BYTES-2")

    def test_contract_stage_record_has_out_and_full_sha(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "01_parts_contract.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"rc": 0}')
        rec = fs.contract_stage_record({"rc": 0, "verdict": "OK", "critical": [],
                                        "new_islands": 0, "lost_islands": 0,
                                        "rc_class": "ok"}, p)
        self.assertEqual(rec["out"], p)
        self.assertEqual(len(rec["sha256"]), 64)
        self.assertEqual(rec["sha256"], fs.file_sha256(p))
        self.assertIs(rec["report_only"], False)

    def test_contract_stage_record_missing_file_sha_none(self):
        rec = fs.contract_stage_record({"rc": 2, "verdict": "SKIP", "critical": [],
                                        "new_islands": 0, "lost_islands": 0,
                                        "rc_class": "error"}, "/no/such/x.json")
        self.assertIsNone(rec["sha256"])
        self.assertEqual(rec["out"], "/no/such/x.json")

    def test_head_follow_without_property_is_recorded_not_silent(self):
        d = fs.head_follow_decision(None, False, False)
        self.assertTrue(d["ok"])
        self.assertFalse(d["applied"])
        self.assertEqual(d["value"], 1.0)
        d2 = fs.head_follow_decision("0.5", False, False)
        self.assertFalse(d2["ok"])
        self.assertIn("torso", d2.get("error", ""))
        d3 = fs.head_follow_decision("0.5", True, True)
        self.assertTrue(d3["ok"] and d3["applied"])
        self.assertEqual(d3["value"], 0.5)
        self.assertFalse(fs.head_follow_decision("nan", True, True)["ok"])

    def test_old_rc_preserves_input_error_two(self):
        self.assertEqual(fs.old_rc_of(2, 0, False, 0), 2)
        self.assertEqual(fs.old_rc_of(0, 2, False, 0), 2)
        self.assertEqual(fs.old_rc_of(1, 0, False, 0), 3)
        self.assertEqual(fs.old_rc_of(0, 1, False, 0), 4)

    def test_archive_canonical_preserves_old_and_supersedes_stage(self):
        d = tempfile.mkdtemp()
        canonical = os.path.join(d, "03_audit.json")
        with open(canonical, "w", encoding="utf-8") as f:
            f.write("OLD")
        stages = [{"stage": "audit", "out": canonical, "sha256": "x"}]
        arch = fs.archive_canonical(canonical, "g6_smooth", stages)
        self.assertEqual(arch, os.path.join(d, "03_audit_pre_g6_smooth.json"))
        self.assertEqual(open(arch, encoding="utf-8").read(), "OLD")
        self.assertEqual(stages[0]["out"], arch)
        self.assertEqual(stages[0]["sha256"], fs.file_sha256(arch))
        self.assertEqual(stages[0]["superseded_by"], canonical)

    def test_mark_abort_records_stage_and_keeps_existing_verdict(self):
        m = {"stages": [{"stage": "split"}]}
        fs.mark_abort(m, "split_contract", 1, "fail")
        self.assertEqual(m["aborted_stage"], "split_contract")
        self.assertEqual(m["aborted_rc"], 1)
        self.assertEqual(m["aborted_qa"], "fail")
        self.assertEqual(m["verdict"], "ABORTED")
        m2 = {"verdict": ["FAIL"]}
        fs.mark_abort(m2, "rerun", 4, "fail")
        self.assertEqual(m2["verdict"], ["FAIL"])
        self.assertEqual(m2["aborted_stage"], "rerun")

    def test_bind_flow_flushes_manifest_on_abort(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "bind", "bind_flow.py"), encoding="utf-8").read()
        self.assertIn("mark_abort", src)
        self.assertIn("_flush_manifest", src)

    def test_bind_flow_wires_canonical_helpers(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "bind", "bind_flow.py"), encoding="utf-8").read()
        self.assertIn("copy_source_snapshot", src)
        self.assertIn("contract_stage_record", src)
        self.assertIn("head_follow_decision", src)
        self.assertIn("archive_canonical", src)
        self.assertIn("publish_file", src)

    def test_sheet_records_hash_every_sheet(self):
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "p1.png"), os.path.join(d, "p2.png")
        open(a, "wb").write(b"1")
        open(b, "wb").write(b"2")
        recs = fs.sheet_records([a, b])
        self.assertEqual([r["path"] for r in recs], [a, b])
        self.assertEqual([r["sha256"] for r in recs], [fs.file_sha256(a), fs.file_sha256(b)])
        self.assertTrue(all(len(r["sha256"]) == 64 for r in recs))

    def test_publish_file_replaces_canonical_atomically(self):
        d = tempfile.mkdtemp()
        src = os.path.join(d, "02_reheat_g6_smooth.blend")
        canonical = os.path.join(d, "02_reheat.blend")
        open(src, "wb").write(b"NEW")
        open(canonical, "wb").write(b"OLD")
        sha = fs.publish_file(src, canonical)
        self.assertEqual(open(canonical, "rb").read(), b"NEW")
        self.assertEqual(sha, fs.file_sha256(canonical))
        self.assertEqual([x for x in os.listdir(d) if x.endswith(".tmp")], [])




class TestG6HealDecision(unittest.TestCase):
    def test_over_limit_only_when_g6_fails_and_skin(self):
        gate = {"g6": {"verdict": "FAIL SKIN+CLOTH", "parts": [
            {"part": "arm_L", "class": "skin", "p999": 1.7},
            {"part": "leg_R", "class": "skin", "p999": 2.55},
            {"part": "leg_L", "class": "skin", "p999": 2.41},
            {"part": "skirt", "class": "cloth", "p999": 5.0},
            {"part": "hair", "class": "hair", "p999": 3.1},
        ]}}
        self.assertEqual(fs.g6_over_skin_parts(gate, 2.0), ["leg_R", "leg_L"])
        self.assertEqual(fs.g6_over_skin_parts(gate, 2.5), ["leg_R"])
        self.assertAlmostEqual(fs.g6_skin_worst_p999(gate), 2.55)

    def test_warn_verdict_stops_healing(self):
        gate = {"g6": {"verdict": "WARN SKIN", "parts": [
            {"part": "leg_R", "class": "skin", "p999": 2.01}]}}
        self.assertEqual(fs.g6_over_skin_parts(gate, 2.0), [])
        self.assertAlmostEqual(fs.g6_skin_worst_p999(gate), 2.01)

    def test_missing_or_malformed_parts_are_safe(self):
        self.assertEqual(fs.g6_over_skin_parts({}, 2.0), [])
        self.assertEqual(fs.g6_over_skin_parts({"g6": {"verdict": "FAIL", "parts": [
            {"part": "x", "class": "skin", "p999": "bad"}]}}, 2.0), [])
        self.assertEqual(fs.g6_skin_worst_p999({"g6": {"verdict": "FAIL"}}), 0.0)

    def test_continue_only_when_rounds_left_and_metric_improved(self):
        self.assertTrue(fs.g6_should_continue_heal(1, 3, 2.55, 2.20))
        self.assertFalse(fs.g6_should_continue_heal(3, 3, 2.20, 2.01))
        self.assertFalse(fs.g6_should_continue_heal(1, 3, 2.55, 2.55))
        self.assertFalse(fs.g6_should_continue_heal(1, 3, 2.55, 2.56))




class TestHealDecision(unittest.TestCase):
    def _gate(self, verdict, skin=1.0, g6t=1.0, g6v="FAIL SKIN"):
        return {
            "verdict": verdict,
            "g6": {"verdict": g6v, "parts": [
                {"part": "leg_R", "class": "skin", "p999": skin}]},
            "g6t": {"verdict": "FAIL CLOTH", "worst": {"p999": g6t}},
        }

    def test_g6_skin_improved_same_rank_accepts(self):
        a = self._gate("FAIL", skin=3.77)
        b = self._gate("FAIL", skin=2.55)
        ok, why = fs.heal_decision(a, b, "g6_skin")
        self.assertTrue(ok, why)

    def test_gate_rank_improved_accepts_even_if_metric_flat(self):
        a = self._gate("FAIL", skin=2.01)
        b = self._gate("OK（G6 WARN）", skin=2.01)
        ok, why = fs.heal_decision(a, b, "g6_skin")
        self.assertTrue(ok, why)

    def test_gate_rank_worsened_rejects(self):
        a = self._gate("FAIL", skin=2.0)
        b = self._gate("OK", skin=2.5)
        # 不合法场景也按闸门等级：FAIL→OK 是改善；这里反过来 OK→FAIL 必须拒绝
        ok, why = fs.heal_decision(b, a, "g6_skin")
        self.assertFalse(ok, why)

    def test_g6_skin_not_improved_rejects(self):
        a = self._gate("FAIL", skin=2.55)
        b = self._gate("FAIL", skin=2.555)
        ok, why = fs.heal_decision(a, b, "g6_skin")
        self.assertFalse(ok, why)

    def test_g6t_regression_rejected(self):
        """真实蕾娜强制 --limit-cloth 0.5：g6t_smooth 后 g6t p999 1.635→2.996、G6 cloth 也恶化。"""
        a = self._gate("FAIL", g6t=1.635)
        b = self._gate("FAIL", g6t=2.996)
        ok, why = fs.heal_decision(a, b, "g6t")
        self.assertFalse(ok, why)

    def test_g6t_improved_accepted(self):
        a = self._gate("FAIL", g6t=3.3)
        b = self._gate("FAIL", g6t=2.6)
        ok, why = fs.heal_decision(a, b, "g6t")
        self.assertTrue(ok, why)

    def test_missing_after_gate_rejects(self):
        ok, why = fs.heal_decision(self._gate("FAIL"), {}, "g6_skin")
        self.assertFalse(ok, why)
        ok2, why2 = fs.heal_decision(self._gate("FAIL"), {"verdict": ""}, "g6_skin")
        self.assertFalse(ok2, why2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
