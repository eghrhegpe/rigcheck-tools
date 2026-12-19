# -*- coding: utf-8 -*-
"""test_repo_hygiene.py — 仓边界体检的回归（2026-12-03）。

钉住四件事：
1. 非 ASCII 文件名不能被 git 的 quotepath 引号污染后缀（实测曾凭空多出 490 条「未分类」）；
2. 同一条规则不能套到所有仓：3D 资产链/不变量层收二进制 = 违例，游戏工程/第三方 clone 只报数；
3. 配了 LFS 就不再喊「clone 体积线性涨」；
4. 漂在仓库外、有模型文件却没有 .git 的容器要报出来（`rigcheck-binding` 当年就是这种形状）。

跑法：python test_repo_hygiene.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.ci import repo_hygiene as rp  # noqa: E402

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


def _git(repo: Path, *args):
    # 钩子可能导出 GIT_DIR/GIT_INDEX_FILE；临时仓的 git 调用必须剥掉，否则会改到外层仓。
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    env.update(ENV)
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def repo(self, name: str, files: dict[str, str], attributes: str = "") -> Path:
        d = self.root / name
        d.mkdir(parents=True)
        _git(d, "init", "-q")
        for rel, body in files.items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        if attributes:
            (d / ".gitattributes").write_text(attributes, encoding="utf-8")
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "x")
        return d


class TestQuotepath(_Base):
    def test_non_ascii_name_keeps_suffix(self):
        """中文名 .json 必须算文本：曾因 quotepath 变成 `.json"` 全归「未分类」。"""
        d = self.repo("assets-3d-model", {"千恋万花-丛雨/asset.json": "{}"})
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["binary"], 0)
        self.assertEqual(row["other"], 0)
        self.assertEqual(row["text"], 1)


class TestVerdict(_Base):
    def test_binary_in_chain_is_violation(self):
        d = self.repo("rigcheck-assets", {"a.glb": "x", "readme.md": "x"})
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["verdict"], "violation")
        self.assertEqual(row["binary"], 1)

    def test_binary_with_lfs_still_violation_but_no_size_warning(self):
        d = self.repo("rigcheck-assets", {"a.glb": "x", ".invar-only": ""},
                      attributes="*.glb filter=lfs diff=lfs merge=lfs -text\n")
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["verdict"], "violation")
        self.assertTrue(row["lfs"])
        self.assertNotIn("无 LFS", "".join(row["why"]))

    def test_game_repo_binary_is_info_only(self):
        d = self.repo("MyGame", {"project.godot": "x", "icon.png": "x"})
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["verdict"], "info")
        self.assertNotIn(row["verdict"], ("violation",))

    def test_worktree_not_judged(self):
        d = self.root / "wt"
        d.mkdir()
        (d / ".git").write_text("gitdir: D:/x/.git/worktrees/wt\n", encoding="utf-8")
        self.assertEqual(rp.kind_of(d), "worktree")


class TestInvar(_Base):
    """不变量仓的判据是目录，不是扩展名（README：只收「原生生成物 + 参考图」）。"""

    def test_art_and_gen_src_binaries_are_legal(self):
        d = self.repo("rigcheck-assets",
                      {".invar-only": "", "千恋万花-丛雨/和服/参考图/权威源立绘/a.png": "x",
                       "千恋万花-丛雨/和服/生成源（tripo3d-p2）/智能网格/b.obj": "x"},
                      attributes="")
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["kind"], "invar")
        self.assertEqual(row["verdict"], "ok", row["why"])
        self.assertEqual(row["binary"], 2)

    def test_deliverable_binary_is_violation(self):
        d = self.repo("rigcheck-assets",
                      {".invar-only": "", "千恋万花-丛雨/校服/绑定成品/x.glb": "x"})
        row = rp.check_repo(d, self.root)
        self.assertEqual(row["verdict"], "violation")
        self.assertIn("绑定成品", row["why"][0])


class TestDrift(_Base):
    def test_dir_with_models_without_git_reported(self):
        here = self.repo("assets-3d-model", {"asset.json": "{}"})
        drift = self.root / "rigcheck-binding"
        (drift / "千恋万花-丛雨").mkdir(parents=True)
        (drift / "千恋万花-丛雨" / "x.blend").write_text("x", encoding="utf-8")
        found = rp.find_drift(self.root, [here.resolve()])
        self.assertEqual([d["dir"] for d in found], ["rigcheck-binding"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
