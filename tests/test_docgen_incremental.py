"""table 增量（--only / --skip-pointer）与指针扫描合并正则：只提速，不改口径。

口径不变的证据：`stale()` 对同一批文档必须和参考实现给出同一答案（含 `_rigcheck/` 前缀、
裸名、其他族目录路径不该被误判、名字带扩展名）。
"""
import re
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


@unittest.skipUnless((ROOT / "docs").is_dir(), "需主仓 docs/（独立 worktree 无主仓）")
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


if __name__ == "__main__":
    unittest.main()
