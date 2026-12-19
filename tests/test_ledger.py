"""账仓读数（D11）的三态判词：干净 / 料没了账还在 / 脏到分不开。

失败模式：`git ls-files --deleted` 有件——账里记着一份读数，文档引证它，点开却是空的。
这类不是「没提交」而是「账在说谎」，必须红，不能并进「脏件多」的黄。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.reports import ledger  # noqa: E402


def _git(cwd, *args, env=None):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                   text=True, env=env or os.environ)


class LedgerVerdict(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        _git(self.tmp, "init", "-q")
        (self.tmp / "a.json").write_text("{}", encoding="utf-8")
        _git(self.tmp, "add", "-A")
        _git(self.tmp, "commit", "-qm", "init", env=self.env)

    def test_clean_is_ok(self):
        s = ledger.scan(self.tmp)
        self.assertTrue(s["ok"], s)
        self.assertEqual(ledger.verdict(s)[0], "OK")
        self.assertEqual(s["dirty"], 0)

    def test_tracked_missing_is_red_even_if_otherwise_clean(self):
        (self.tmp / "a.json").unlink()
        s = ledger.scan(self.tmp)
        v, why = ledger.verdict(s)
        self.assertEqual(v, "RED")
        self.assertIn("a.json", " ".join(s["missing"]))
        self.assertTrue(any("不在盘" in w for w in why), why)

    def test_dirty_thresholds(self):
        for i in range(ledger.YELLOW_DIRTY):
            (self.tmp / f"w{i}.json").write_text("1", encoding="utf-8")
        s = ledger.scan(self.tmp)
        self.assertEqual(s["untracked"], ledger.YELLOW_DIRTY)
        self.assertEqual(ledger.verdict(s)[0], "YELLOW")
        for i in range(ledger.RED_DIRTY - ledger.YELLOW_DIRTY):
            (self.tmp / f"r{i}.json").write_text("1", encoding="utf-8")
        s = ledger.scan(self.tmp)
        self.assertEqual(ledger.verdict(s)[0], "RED")

    def test_not_a_repo_is_skip(self):
        s = ledger.scan(Path(tempfile.mkdtemp()))
        self.assertFalse(s["ok"])
        self.assertEqual(ledger.verdict(s)[0], "SKIP")

    def test_check_exit_code(self):
        (self.tmp / "a.json").unlink()
        self.assertEqual(ledger.main([str(self.tmp), "--check"]), 1)
        # 干净仓 --check 必须 0
        clean = Path(tempfile.mkdtemp())
        _git(clean, "init", "-q")
        (clean / "b.json").write_text("{}", encoding="utf-8")
        _git(clean, "add", "-A")
        _git(clean, "commit", "-qm", "init", env=self.env)
        self.assertEqual(ledger.main([str(clean), "--check"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
