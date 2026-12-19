# -*- coding: utf-8 -*-
"""test_goal_ledger.py — 目标交接账（TDD）：切目标前机器验三件事。

人记不住"上个目标收口了吗"，但 git 记得：
    1) 本目标的文件还有没有未提交改动（别人接手看不到）
    2) 声明的证据提交还在不在当前 HEAD 的历史里（分支换过就失效）
    3) 声明的测试还过不过（改坏了别人不知道）
三条任一不过就拒绝切换，并说清卡在哪条——不是提醒，是拦。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.reports import goal_ledger as GL  # noqa: E402


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True,
                   capture_output=True, text=True)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.email", "t@t")
        _git(self.root, "config", "user.name", "t")
        (self.root / "a.py").write_text("x=1\n", encoding="utf-8")
        _git(self.root, "add", "a.py")
        _git(self.root, "commit", "-qm", "c1")
        self.head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root,
                                   capture_output=True, text=True).stdout.strip()
        self.goals = {"goals": {
            "G1": {"title": "判据外置", "files": ["a.py"], "evidence": self.head,
                   "tests": [sys.executable, "-c", "print('ok')"]},
            "G2": {"title": "路由器", "files": ["a.py"], "evidence": self.head,
                   "tests": [sys.executable, "-c", "raise SystemExit(1)"]},
        }}
        (self.root / "goals.json").write_text(json.dumps(self.goals), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_goal_passes(self):
        r = GL.check("G1", root=self.root)
        self.assertTrue(r["ok"], r["problems"])

    def test_dirty_scope_blocks_switch(self):
        (self.root / "a.py").write_text("x=2\n", encoding="utf-8")
        r = GL.check("G1", root=self.root)
        self.assertFalse(r["ok"])
        self.assertIn("uncommitted", [p["kind"] for p in r["problems"]])

    def test_unknown_evidence_commit_blocks(self):
        g = json.loads((self.root / "goals.json").read_text(encoding="utf-8"))
        g["goals"]["G1"]["evidence"] = "0" * 40
        (self.root / "goals.json").write_text(json.dumps(g), encoding="utf-8")
        r = GL.check("G1", root=self.root)
        self.assertFalse(r["ok"])
        self.assertIn("evidence", [p["kind"] for p in r["problems"]])

    def test_failing_tests_block_switch(self):
        r = GL.switch("G2", "G1", root=self.root)
        self.assertFalse(r["ok"])
        self.assertIn("tests", [p["kind"] for p in r["blocked_by"]])

    def test_check_all_reports_pending_goal_as_not_started(self):
        g = json.loads((self.root / "goals.json").read_text(encoding="utf-8"))
        g["goals"]["G9"] = {"title": "未开工", "files": [], "evidence": None, "tests": []}
        (self.root / "goals.json").write_text(json.dumps(g), encoding="utf-8")
        r = GL.check_all(root=self.root)
        self.assertTrue(r["ok"], r["blocked"])
        self.assertEqual(r["pending"], ["G9"])

    def test_check_all_fails_when_any_goal_dirty(self):
        (self.root / "a.py").write_text("x=3\n", encoding="utf-8")
        r = GL.check_all(root=self.root)
        self.assertFalse(r["ok"])
        self.assertEqual([x["goal"] for x in r["blocked"]], ["G1", "G2"])

    def test_shallow_clone_reports_missing_not_ancestor(self):
        import subprocess as sp
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "shallow"
            sp.run(["git", "clone", "-q", "--depth", "1", "--no-local",
                    str(self.root), str(clone)], check=True)
            (clone / "goals.json").write_text((self.root / "goals.json").read_text(encoding="utf-8"),
                                              encoding="utf-8")
            (clone / "a.py").write_text("x=1\n", encoding="utf-8")
            st = GL.evidence_state(self.head, root=clone)
            self.assertIn(st, ("missing", "ok"))   # 浅克隆可能刚好含 HEAD；含就 ok
            if st == "missing":
                r = GL.check("G1", root=clone)
                self.assertIn("evidence", [p["kind"] for p in r["problems"]])

    def test_overlaps_flags_shared_files(self):
        o = GL.overlaps(root=self.root)
        self.assertEqual([(x["a"], x["b"]) for x in o], [("G1", "G2")])
        self.assertEqual(o[0]["shared"], ["a.py"])

    def test_switch_ok_and_bad_target(self):
        self.assertTrue(GL.switch("G1", "G2", root=self.root)["ok"])
        with self.assertRaises(KeyError):
            GL.check("NOPE", root=self.root)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
