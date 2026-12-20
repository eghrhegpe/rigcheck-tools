"""table 增量（--only / --skip-pointer）与指针扫描合并正则：只提速，不改口径。

口径不变的证据：`stale()` 对同一批文档必须和参考实现给出同一答案（含 `_rigcheck/` 前缀、
裸名、其他族目录路径不该被误判、名字带扩展名）。
"""
import argparse
import re
import subprocess
import tempfile
from contextlib import ExitStack
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]      # _rigcheck
sys.path.insert(0, str(HERE))
from paths_hash import main_repo_root  # noqa: E402
ROOT = main_repo_root(HERE)                     # 主仓：docs/ 在这层（兼容同级 worktree）

from infrastructure.docs import docgen  # noqa: E402
from infrastructure.docs import docs_pointer_fix as D  # noqa: E402


def _stale_reference(text, moved):
    """2026-12-15 之前的实现，逐字保留作参照。"""
    out = []
    text = D.prose(text)
    for stem in moved:
        hit = (f"_rigcheck/{stem}" in text
               or re.search(rf"(?<![\w/]){re.escape(stem)}(?![\w])", text))
        if hit and stem not in out:
            out.append(stem)
    return out


class PointerScanEquivalence(unittest.TestCase):
    MOVED = {"glb_probe.py": "glb/glb_probe.py", "gone.py": "legacy/gone.py",
             "run.py": "run.py"}

    CASES = [
        "a gone.py b stay.py",                       # 裸名
        "见 `_rigcheck/glb_probe.py` 与正文",         # 旧前缀
        "在 glb/glb_probe.py 里已经搬好",             # 其他族目录路径：不算旧指针
        "xgone.py 是另一个文件",                       # 词内不算
        "gone.pyz 不是",                              # 扩展名延伸不算
        "<!-- auto:x -->\n_rigcheck/gone.py\n<!-- /auto -->",   # 块内也照旧判
    ]

    def test_matches_reference(self):
        for text in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(sorted(D.stale(text, self.MOVED)),
                                 sorted(_stale_reference(text, self.MOVED)))

    def test_bare_and_prefixed_both_hit(self):
        self.assertIn("gone.py", D.stale("a gone.py b", self.MOVED))
        self.assertIn("glb_probe.py", D.stale("`_rigcheck/glb_probe.py`", self.MOVED))

    def test_family_path_not_flagged(self):
        self.assertEqual(D.stale("glb/glb_probe.py 已搬好", self.MOVED), [])

    def test_pattern_cache_reused(self):
        D._PAT.clear()
        D.stale("x", self.MOVED)
        first = len(D._PAT)
        D.stale("y", self.MOVED)
        self.assertEqual(len(D._PAT), first)


@unittest.skipUnless((ROOT / "docs").is_dir(), "需主仓 docs/（独立 worktree checkout 无主仓 docs）")
class OnlyRestrictsTargets(unittest.TestCase):
    def test_only_uses_declared_globs(self):
        full = docgen._targets(ROOT)
        one = docgen._targets(ROOT, ["docs-index"])
        self.assertEqual([p.name for p in one], ["INDEX.md"])
        self.assertTrue(set(one) <= set(full))

    def test_unknown_block_yields_nothing(self):
        self.assertEqual(docgen._targets(ROOT, ["no-such-block"]), [])


class LazyTruth(unittest.TestCase):
    def test_not_loaded_until_read(self):
        calls = []

        def fake_truth(root):
            calls.append(root)
            return {"assets": {}}

        with mock.patch.object(docgen, "_truth", fake_truth):
            t = docgen._LazyTruth(HERE)
            self.assertEqual(calls, [])
            self.assertIn("assets", t)
            self.assertEqual(len(calls), 1)
            t.get("assets")
            self.assertEqual(len(calls), 1)     # 只加载一次

    def test_get_default_does_not_lie(self):
        with mock.patch.object(docgen, "_truth", lambda root: {"a": 1}):
            t = docgen._LazyTruth(HERE)
            self.assertEqual(t.get("b", "dflt"), "dflt")

class ScopedDocgen(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.doc = self.root / "README.md"
        self.start = (
            "# Handwritten\n\n"
            "<!-- auto:target -->\nold block\n<!-- /auto -->\n"
            "Inline <!--auto:target-->old inline<!--/auto-->.\n"
            "<!-- auto:other -->\nstale block\n<!-- /auto -->\n"
            "Other <!--auto:other-->stale inline<!--/auto-->.\n"
            "Fact <!--fact:asset::tri-->12<!--/fact-->.\n"
        )
        self.doc.write_text(self.start, encoding="utf-8")
        self.other = mock.Mock(return_value="other new")
        self.fact = mock.Mock(return_value="15")
        self.ledger = mock.Mock(return_value=(None, None))
        stack.enter_context(mock.patch.object(docgen, "GENERATORS", {
            "target": (lambda root, truth: "target new", ("README.md",)),
            "other": (self.other, ("README.md",)),
        }))
        stack.enter_context(mock.patch.object(docgen, "_truth", return_value={}))
        stack.enter_context(mock.patch.object(docgen, "_render_fact", self.fact))
        stack.enter_context(mock.patch.object(docgen, "_ledger_for", self.ledger))

    def test_only_checks_and_regenerates_requested_blocks(self):
        problems, _ = docgen.check(self.root, only=["target"])
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(all("auto:target" in issue for issue in problems))
        self.assertEqual(docgen.write(self.root, only=["target"]), (1, []))
        expected = self.start.replace("old block", "target new").replace("old inline", "target new")
        self.assertEqual(self.doc.read_text(encoding="utf-8"), expected)
        self.assertEqual(docgen.check(self.root, only=["target"])[0], [])
        self.assertEqual(docgen.write(self.root, only=["target"]), (0, []))
        self.other.assert_not_called()
        self.fact.assert_not_called()
        self.ledger.assert_not_called()

    def test_scoped_write_preserves_parallel_fact_change_in_git_merge(self):
        base = self.root / "base"
        peer = self.root / "peer"
        # Leave unchanged context between the generated block and the fact.
        original = self.start.replace("Fact ", "\nseparate paragraph\n\nFact ")
        base.write_text(original, encoding="utf-8")
        self.doc.write_text(original, encoding="utf-8")
        peer.write_text(original.replace("-->12<!--/fact", "-->20<!--/fact"), encoding="utf-8")
        self.assertEqual(docgen.write(self.root, only=["target"]), (1, []))
        merged = subprocess.run(["git", "merge-file", "-p", str(self.doc), str(base), str(peer)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(merged.returncode, 0, merged.stdout + merged.stderr)
        self.assertIn("target new", merged.stdout)
        self.assertIn("-->20<!--/fact", merged.stdout)

    def test_unscoped_still_checks_and_writes_other_blocks_and_facts(self):
        self.assertEqual(len(docgen.check(self.root)[0]), 5)
        self.assertEqual(docgen.write(self.root), (1, []))
        self.assertEqual(docgen.check(self.root)[0], [])
        self.assertIn("Fact <!--fact:asset::tri-->15<!--/fact-->", self.doc.read_text(encoding="utf-8"))
        self.ledger.assert_called()

    def test_other_parsed_markers_do_not_mask_fenced_selected_block(self):
        self.doc.write_text(
            "```\n<!-- auto:target -->\nstale\n<!-- /auto -->\n```\n"
            "Other <!--auto:other-->other new<!--/auto-->.\n", encoding="utf-8")
        problems, _ = docgen.check(self.root, only=["target"])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("代码围栏", problems[0])


class ScopedTableCommand(unittest.TestCase):
    def test_scoped_staged_read_bypasses_full_cache_and_splits_hook_selector(self):
        import run

        args = argparse.Namespace(path=str(run.HERE.parent), staged=True, write=False,
                                  only=["tool-index,tool-count", "tool-count-short"])
        with mock.patch.object(run.gate_cache, "cached", return_value=0) as cached, \
                mock.patch.object(docgen, "check", return_value=(["stale"], [])) as check:
            self.assertEqual(run.cmd_table(args), 1)
        cached.assert_not_called()
        check.assert_called_once_with(run.HERE.parent, only=["tool-index", "tool-count", "tool-count-short"],
                                      staged=True)

    def test_unscoped_staged_read_also_bypasses_full_cache(self):
        import run

        args = argparse.Namespace(path=str(run.HERE.parent), staged=True, write=False, only=None)
        with mock.patch.object(run.gate_cache, "cached", return_value=0) as cached, \
                mock.patch.object(docgen, "check", return_value=(["stale"], [])):
            self.assertEqual(run.cmd_table(args), 1)
        cached.assert_not_called()

    def test_unknown_selector_is_not_a_green_noop(self):
        import run

        args = argparse.Namespace(path=str(run.HERE.parent), staged=False, write=False,
                                  only=["docs-index,typo"])
        with mock.patch.object(docgen, "check", return_value=([], [])) as check, \
                mock.patch.object(run.gate_cache, "cached", side_effect=lambda name, fn: fn()):
            self.assertEqual(run.cmd_table(args), 2)
        check.assert_not_called()

    def test_scoped_write_does_not_run_prose_rewrite(self):
        import run

        args = argparse.Namespace(path=str(run.HERE.parent), staged=True, write=True,
                                  only=["docs-index"], skip_pointer=False)
        with mock.patch.object(docgen, "write", return_value=(0, [])) as write, \
                mock.patch.object(D, "table", return_value={}), \
                mock.patch.object(D, "run", return_value=(0, 0)) as rewrite:
            self.assertEqual(run.cmd_table(args), 0)
        write.assert_called_once()
        rewrite.assert_not_called()


if __name__ == "__main__":
    unittest.main()
