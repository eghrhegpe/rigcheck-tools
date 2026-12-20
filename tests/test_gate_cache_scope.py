# -*- coding: utf-8 -*-
"""gate_cache 的路径窄化（GATE_PATHS）负控：便宜不能换来「该红的没红」。

两个方向都要测，缺一半就是没测：
  · **不该失效**：无关路径（baselines/、assets）被并行会话改动 → 键必须不变，否则缓存白建；
  · **必须失效**：闸门真读的路径（docs/、工具仓脚本）一改 → 键必须变，否则拿旧判词冒充新结果。

用临时 git 仓做，不碰真仓（真仓正在被别的会话写）。
"""
import os
import subprocess
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.ci import gate_cache as GC   # noqa: E402


# 提交期跑本测试时，git 会把 GIT_DIR / GIT_INDEX_FILE 塞进环境；不清掉，
# 下面的 `git -C <tmp>` 会被这些变量盖掉，直接写进正在提交的仓（2026-12-15 真踩到：
# 本仓 index 多出一条 baselines/big.json，提交报 invalid object）。
_LEAK = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
         "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_PREFIX")


def _clean_env():
    return {k: v for k, v in os.environ.items() if k not in _LEAK}


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, env=_clean_env(),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class SaveKeyMatchesLookupTest(unittest.TestCase):
    """查表键与落盘键必须同口径：漏传 paths 时命中率恒 0，而单看一次运行看不出来。"""

    def test_second_call_hits_with_paths(self):
        tmp = Path(tempfile.mkdtemp())
        old_dir = GC.CACHE_DIR
        GC.CACHE_DIR = tmp
        GC.GATE_SCOPE["zz_probe"] = ["_rigcheck"]
        GC.GATE_PATHS["zz_probe"] = {"_rigcheck": (":(top,glob)*.py",)}
        calls = []
        try:
            def fn():
                calls.append(1)
                print("body-ok")
                return 0
            rc1 = GC.cached("zz_probe", fn)
            rc2 = GC.cached("zz_probe", fn)
        finally:
            GC.CACHE_DIR = old_dir
            GC.GATE_SCOPE.pop("zz_probe", None)
            GC.GATE_PATHS.pop("zz_probe", None)
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertEqual(len(calls), 1, "第二次没命中：落盘键与查表键不同口径")


class ScopeKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "docs").mkdir()
        (root / "baselines").mkdir()
        (root / "docs" / "016-tool_index.md").write_text("v1\n", encoding="utf-8")
        (root / "baselines" / "big.json").write_text("{}\n", encoding="utf-8")
        (root / "README.md").write_text("r1\n", encoding="utf-8")
        _git(root, "init", "-q")
        _git(root, "add", "-A")
        _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
        self.root = root
        self._old_root = GC.ROOT
        GC.ROOT = root          # tree_key 用 ROOT / repo 拼路径
        self._old_env = {k: os.environ.get(k) for k in _LEAK}
        for k in _LEAK:         # tree_key 内部也要跑 git，同样不许继承提交期的变量
            os.environ.pop(k, None)

    def tearDown(self):
        GC.ROOT = self._old_root
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def key(self, paths=None):
        return GC.tree_key(scope=(".",), paths=paths)

    def test_unrelated_path_change_keeps_key(self):
        """baselines/ 里加个文件：不是 table 闸读的盘，键不许变。"""
        paths = {".": ("docs", "README.md")}
        before = self.key(paths)
        (self.root / "baselines" / "noise.json").write_text('{"x":1}\n', encoding="utf-8")
        self.assertEqual(before, self.key(paths), "无关路径不该让 table 判词失效")

    def test_docs_change_must_invalidate(self):
        """docs/ 里的生成块被改：键必须变，否则改了不重算就是旧判词。"""
        paths = {".": ("docs", "README.md")}
        before = self.key(paths)
        (self.root / "docs" / "016-tool_index.md").write_text("v2\n", encoding="utf-8")
        self.assertNotEqual(before, self.key(paths), "docs 改了必须失效")

    def test_readme_change_must_invalidate(self):
        """根 README 带行内计数块，也算 table 的读盘入口，漏了就静默放行。"""
        paths = {".": ("docs", "README.md")}
        before = self.key(paths)
        (self.root / "README.md").write_text("r2\n", encoding="utf-8")
        self.assertNotEqual(before, self.key(paths), "README 改了必须失效")

    def test_no_paths_means_whole_repo(self):
        """不给路径（老口径）：无关路径的改动也要让键变——这是保守方向的对照。"""
        before = self.key(None)
        (self.root / "baselines" / "noise.json").write_text('{"x":1}\n', encoding="utf-8")
        self.assertNotEqual(before, self.key(None), "整仓口径下任何脏文件都应失效")

    def test_paths_of_other_repo_not_applied(self):
        """路径表里只给了别的仓：本仓必须退回整仓口径（不能把不相干的路径当过滤器）。"""
        before = self.key({"_rigcheck": (".",)})
        (self.root / "baselines" / "noise2.json").write_text("{}\n", encoding="utf-8")
        self.assertNotEqual(before, self.key({"_rigcheck": (".",)}), "本仓没被限定时不该窄化")


class ToolRepoNarrowTest(unittest.TestCase):
    """工具仓的路径表必须是 `*.py` 而不是 `.`：子目录脚本改动不该让 table 判词失效。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "docs").mkdir()
        (root / "bind").mkdir()
        (root / "docs" / "016.md").write_text("v1\n", encoding="utf-8")
        (root / "run.py").write_text("x=1\n", encoding="utf-8")
        (root / "bind" / "views.py").write_text("y=1\n", encoding="utf-8")
        _git(root, "init", "-q")
        _git(root, "add", "-A")
        _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
        self.root = root
        self._old_root = GC.ROOT
        GC.ROOT = root
        self._old_env = {k: os.environ.get(k) for k in _LEAK}
        for k in _LEAK:
            os.environ.pop(k, None)

    def tearDown(self):
        GC.ROOT = self._old_root
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def key(self):
        return GC.tree_key(scope=(".",), paths={".": GC.GATE_PATHS["table"]["_rigcheck"]})

    def test_subdir_script_change_does_not_invalidate(self):
        before = self.key()
        (self.root / "bind" / "views.py").write_text("y=2\n", encoding="utf-8")
        self.assertEqual(before, self.key(), "子目录脚本改动不该让 table 判词失效")

    def test_root_script_change_does_invalidate(self):
        before = self.key()
        (self.root / "run.py").write_text("x=2\n", encoding="utf-8")
        self.assertNotEqual(before, self.key(), "根级脚本一改，tool-index 必须重算")


class ScopeTableTest(unittest.TestCase):
    def test_table_paths_cover_all_read_entries(self):
        """table 闸的路径表必须把 docs 与根 README 都列进来（加块进了根 README 就会漏）。"""
        lim = GC.GATE_PATHS["table"]["."]
        self.assertIn("docs", lim)
        self.assertIn("README.md", lim)

    def test_reports_paths_cover_block_sources(self):
        """账仓窄化必须覆盖 docgen.SOURCES 里引用的每个 reports 路径，漏一个就是静默旧判词。"""
        import re
        src = (Path(GC.HERE) / "infrastructure" / "docs" / "docgen.py").read_text(encoding="utf-8")
        need = set(re.findall(r'"_rigcheck/reports/([A-Za-z0-9_\-./*]+)"', src))
        tops = {n.split("/")[0] for n in need if not n.endswith("*")} | \
               {n.split("/")[0] for n in need if n.endswith("*")}
        tops = {t for t in tops if t and "*" not in t}
        lim = set(GC.GATE_PATHS["table"]["_rigcheck/reports"])
        missing = {t for t in tops if t not in lim}
        self.assertFalse(missing, "账仓窄化漏了真源：%r" % sorted(missing))

    def test_table_scope_includes_tool_repo(self):
        """table 读工具仓 HEAD 与脚本：scope 里没有 _rigcheck 就永远不失效。"""
        self.assertIn("_rigcheck", GC.GATE_SCOPE["table"])


class VolumeLayoutTest(unittest.TestCase):
    def test_prefer_nested_then_sibling_and_keep_missing_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_root = GC.ROOT
            self.addCleanup(setattr, GC, "ROOT", old_root)
            GC.ROOT = Path(tmp) / "main"
            GC.ROOT.mkdir()
            sibling = GC.ROOT.parent / "rigcheck-dist"
            nested = GC.ROOT / sibling.name
            self.assertEqual(GC.repo_path(sibling.name), nested)
            sibling.mkdir()
            self.assertEqual(GC.repo_path(sibling.name), sibling)
            self.assertIsNone(GC.tree_key(scope=(sibling.name,)))
            nested.mkdir()
            self.assertEqual(GC.repo_path(sibling.name), nested)
            self.assertEqual(GC.repo_path("_rigcheck"), GC.ROOT / "_rigcheck")

    def test_tool_repo_key_resolves_real_checkout(self):
        """逻辑工具仓键必须落到真实检出根；独立 worktree 不能落到旧 _rigcheck 壳目录。"""
        tool = GC.repo_path("_rigcheck")
        self.assertTrue((tool / "paths_hash.py").is_file(), f"工具仓键解析错：{tool}")
        self.assertTrue((tool / "architecture.json").is_file(), f"工具仓键解析错：{tool}")
        self.assertEqual(GC.repo_path("_rigcheck/reports"), tool / "reports")


if __name__ == "__main__":
    unittest.main(verbosity=2)
