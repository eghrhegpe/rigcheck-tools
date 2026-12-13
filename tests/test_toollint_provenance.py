# -*- coding: utf-8 -*-
"""toollint 读数门牌：**本机命中数**里掺了多少「还没入库」的件。

为什么要有：
    fast 层的扫描面 = `git ls-files` + `ls-files -o`（untracked 也算），
    而 CI 检出后 untracked=0。于是同一个「新增 3 处」可能是：
        · 本机：3 处都在别人未提交的新文件里 → CI 永远看不到
        · CI：  3 处都在提交里 → 真的要修
    两者长得一样。读数必须自报成分：tracked / untracked / dirty 各多少。

判定口径（刻意保守）：
    tracked   `git ls-files` 里的 .py（含 staged 未提交）
    untracked `git ls-files -o --exclude-standard` 的 .py
    dirty     `git diff --name-only HEAD` 里改过但没提交的 .py
    非 git 树 → {"ok": False, "why": ...}，调用方降级为「无法判定」，不冒充 0。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import toollint as T  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], env=ENV,
                          capture_output=True, text=True)


def _repo(files: dict) -> Path:
    d = Path(tempfile.mkdtemp(prefix="tlprov_"))
    _git(d, "init", "-q")
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", "base")
    return d


class Counts(unittest.TestCase):
    def test_clean_repo(self):
        d = _repo({"a.py": "x = 1\n", "b.py": "y = 2\n"})
        r = T.scan_provenance(d)
        self.assertTrue(r["ok"])
        self.assertEqual(r["tracked"], 2)
        self.assertEqual(r["untracked"], 0)
        self.assertEqual(r["dirty"], 0)

    def test_untracked_counted(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "new.py").write_text("z = 3\n", encoding="utf-8")
        r = T.scan_provenance(d)
        self.assertEqual(r["tracked"], 1)
        self.assertEqual(r["untracked"], 1)
        self.assertEqual(r["dirty"], 0)

    def test_dirty_counted(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "a.py").write_text("x = 2\n", encoding="utf-8")
        r = T.scan_provenance(d)
        self.assertEqual(r["tracked"], 1)
        self.assertEqual(r["dirty"], 1)

    def test_non_py_ignored(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "note.md").write_text("# hi\n", encoding="utf-8")
        (d / "data.json").write_text("{}\n", encoding="utf-8")
        r = T.scan_provenance(d)
        self.assertEqual(r["untracked"], 0)

    def test_not_a_repo_is_unknown_not_zero(self):
        d = Path(tempfile.mkdtemp(prefix="tlprov_"))
        (d / "a.py").write_text("x = 1\n", encoding="utf-8")
        r = T.scan_provenance(d)
        self.assertFalse(r["ok"])
        self.assertIn("why", r)

    def test_label_mentions_uncommitted(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "new.py").write_text("z = 3\n", encoding="utf-8")
        r = T.scan_provenance(d)
        s = T.provenance_label(r)
        self.assertIn("untracked 1", s)
        self.assertIn("未入库", s)

    def test_label_clean(self):
        d = _repo({"a.py": "x = 1\n"})
        r = T.scan_provenance(d)
        self.assertNotIn("未入库", T.provenance_label(r))


class TierPrint(unittest.TestCase):
    """fast 层入口必须把这行打出来，否则读数没有门牌。"""

    def test_run_tier_prints_provenance(self):
        import io
        import contextlib
        d = _repo({"toollint.py": "# stub\n"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                T.run_tier(Path("."), d, tier="fast")
            except Exception:      # noqa: BLE001 - 这里只关心有没有打印
                pass
        self.assertIn("读数门牌", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
