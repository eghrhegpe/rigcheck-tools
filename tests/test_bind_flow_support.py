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


if __name__ == "__main__":
    unittest.main(verbosity=2)
