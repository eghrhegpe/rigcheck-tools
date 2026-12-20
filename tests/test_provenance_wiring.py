"""provenance 接线：三种读数可分、整份指纹可复核、棘轮不接受来源不明的基线。

为什么必须能在临时仓里造差异：真实仓的三个读数总是「碰巧一致」，那种测试永远绿，
一旦嵌套仓/共享 index 的路径算错（本文件就是为此写的——第一版按前缀猜子路径，
把账仓的 3 个文件判成「只在工作树存在」）也发现不了。
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from infrastructure.registry import input_provenance as IP  # noqa: E402


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root)] + list(args),
                          capture_output=True, check=True).stdout.decode()


class TempRepoCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.name", "t")
        _git(self.root, "config", "user.email", "t@t")
        (self.root / "a.py").write_text("print(1)\n", encoding="utf-8")
        (self.root / "b.py").write_text("print(2)\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "c1")

    def tearDown(self):
        self._td.cleanup()

    def test_clean_three_modes_agree(self):
        rels = ["a.py", "b.py"]
        d = IP.diff_modes(self.root, rels)
        self.assertTrue(d["comparable"], d)
        digests = {IP.manifest(self.root, rels, m)["digest"] for m in IP.READ_MODES}
        self.assertEqual(len(digests), 1)

    def test_worktree_only_change(self):
        (self.root / "a.py").write_text("print(99)\n", encoding="utf-8")
        d = IP.diff_modes(self.root, ["a.py", "b.py"])
        self.assertFalse(d["comparable"])
        self.assertEqual(d["pairs"]["worktree_vs_index"]["different"], ["a.py"])
        self.assertEqual(d["pairs"]["index_vs_committed"]["count"], 0)

    def test_staged_change_shows_index_vs_committed(self):
        (self.root / "a.py").write_text("print(99)\n", encoding="utf-8")
        _git(self.root, "add", "a.py")
        d = IP.diff_modes(self.root, ["a.py", "b.py"])
        self.assertEqual(d["pairs"]["worktree_vs_index"]["count"], 0)
        self.assertEqual(d["pairs"]["index_vs_committed"]["different"], ["a.py"])

    def test_bulk_stamp_verifies_then_detects_change(self):
        rels = ["a.py", "b.py"]
        prov = IP.bulk_stamp(self.root, rels, "worktree")
        self.assertEqual(prov["count"], 2)
        self.assertEqual(IP.verify_bulk_with(self.root, prov, rels)[0], IP.OK)
        (self.root / "b.py").write_text("print(77)\n", encoding="utf-8")
        rc, msgs = IP.verify_bulk_with(self.root, prov, rels)
        self.assertEqual(rc, IP.MISMATCH)
        self.assertTrue(any("MISMATCH" in m for m in msgs))

    def test_head_move_is_unjudged_not_pass(self):
        rels = ["a.py"]
        prov = IP.bulk_stamp(self.root, rels, "worktree")
        (self.root / "c.py").write_text("x=1\n", encoding="utf-8")
        _git(self.root, "add", "c.py")
        _git(self.root, "commit", "-qm", "c2")
        rc, msgs = IP.verify_bulk_with(self.root, prov, rels)
        self.assertEqual(rc, IP.UNJUDGED)
        self.assertTrue(any("HEAD" in m for m in msgs))

    def test_accept_baseline_rules(self):
        rels = ["a.py"]
        prov = IP.bulk_stamp(self.root, rels, "worktree")
        ok, why = IP.accept_baseline(self.root, {}, require_mode="worktree")
        self.assertFalse(ok)
        self.assertTrue(any("provenance 缺失" in w for w in why))
        ok, why = IP.accept_baseline(self.root, prov, require_mode="committed", rels=rels)
        self.assertFalse(ok)
        self.assertTrue(any("读模式" in w for w in why))
        ok, why = IP.accept_baseline(self.root, prov, require_mode="worktree", rels=rels)
        self.assertTrue(ok, why)


class RealRepoWiring(unittest.TestCase):
    """真仓只验结构，不验「差异为 0」——并行会话随时在改。"""

    @classmethod
    def setUpClass(cls):
        cls.root = HERE.parent
        # 分层布局后脚本进了族目录/声明层；只收产品脚本核心子树 + 嵌套账仓样点，
        # 不把 800+ 测试件也算进整份指纹（每次 git hash-object 都白读一遍）。
        cls.rels = IP.corpus(cls.root, [
            "_rigcheck/core/**/*.py", "_rigcheck/tools/**/*.py",
            "_rigcheck/infrastructure/**/*.py", "_rigcheck/mesh/**/*.py",
            "_rigcheck/anim/**/*.py", "_rigcheck/reports/critique/ledger.json",
            "docs/016-*.md",
        ])
        cls.prov = IP.bulk_stamp(cls.root, cls.rels, "worktree")
        cls.dm = IP.diff_modes(cls.root, cls.rels)

    def test_manifest_covers_scripts(self):
        self.assertGreater(self.prov["count"], 400)
        self.assertEqual(self.prov["missing"], [])

    def test_nested_repo_paths_resolve(self):
        # 账仓/嵌套仓若按前缀猜子路径，这些文件会全部落到 missing
        for rel in ("_rigcheck/infrastructure/reports/critique_log.py",
                    "_rigcheck/reports/critique/ledger.json"):
            self.assertIn(rel, self.rels if rel in self.rels else IP.corpus(self.root, [rel]))

    def test_three_mode_counts_sane(self):
        # 三份读数不要求条数相同：新增未入库只在工作树、已删未提交只在 index/HEAD。
        counts = self.dm["counts"]
        self.assertGreaterEqual(counts["worktree"], counts["committed"] - 5)
        self.assertGreater(counts["committed"], 400)

    def test_divergence_structure(self):
        for k in ("worktree_vs_index", "worktree_vs_committed", "index_vs_committed"):
            self.assertIn(k, self.dm["pairs"])
        self.assertIsInstance(self.dm["comparable"], bool)

    def test_run_py_record_shape(self):
        import run
        rec = run._provenance_record(self.root, "critique", "worktree")
        self.assertEqual(rec["consumer"], "critique")
        self.assertEqual(rec["mode"], "worktree")
        self.assertIn("divergence", rec)
        self.assertTrue(rec["digest"])


if __name__ == "__main__":
    unittest.main()
