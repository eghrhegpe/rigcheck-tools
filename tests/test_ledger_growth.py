# -*- coding: utf-8 -*-
"""D13：账仓增速读数（ledger.growth）的判据快照。

现状（2026-12-09 建）：ledger 只看脏件总数（150/400 两条线），看不到「谁在倒料」——
一次入账 1101 件里 992 是新增，`fixtures/shots/` 占 402。本测试锁三件事：
1) 只算**新增**（A），同路径跨多次提交只算一件；
2) 窗口外的老提交不计，窗口放大才计；
3) 归到「二级目录」，根级散件单列。
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "ledger.py").is_file():      # 2026-12-11 搬进 tests/ 后要回到工具仓库根
    HERE = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.reports import ledger  # noqa: E402

# 钩子会在 GIT_DIR / GIT_INDEX_FILE / GIT_WORK_TREE 已导出的环境里跑测试：那些变量会压过
# `git -C <临时仓>`，把临时仓的 `commit` 打成「用外层仓的索引建树」。2026-12-11 实测：
# 钩子里跑本文件 → `invalid object 9e26dfee… for 'fx/0.json'`，而 fx/0.json 是**本文件的临时仓**
# 造的样例目录，任何真仓都没有这个文件——读起来像仓库损坏，实际是环境变量没剥。
for _k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
           "GIT_COMMON_DIR", "GIT_PREFIX"):
    os.environ.pop(_k, None)


def _git(repo: Path, *args: str, env: dict | None = None) -> None:
    e = dict(os.environ, **(env or {}))
    cp = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=e)
    if cp.returncode != 0:
        raise AssertionError(f"git {args} 失败：{cp.stderr}")


class GrowthTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.repo = Path(self._td.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        (self.repo / "old").mkdir()
        (self.repo / "old" / "a.json").write_text("{}", encoding="utf-8")
        _git(self.repo, "add", "-A")
        old_ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 10 * 86400))
        _git(self.repo, "commit", "-qm", "old", f"--date={old_ts}",
             env={"GIT_COMMITTER_DATE": old_ts})

    def tearDown(self):
        self._td.cleanup()

    def _commit_new(self, rels):
        for rel in rels:
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "new")

    def test_counts_new_only_and_buckets(self):
        self._commit_new(["fixtures/shots/a.json", "fixtures/shots/b.json",
                          "texture/x/y.json", "root.json"])
        g = ledger.growth(self.repo, days=7)
        self.assertTrue(g["ok"])
        self.assertEqual(g["added"], 4)          # old/ 是 10 天前，不算
        self.assertEqual(g["root_level"], 1)
        keys = dict(g["dirs"])
        self.assertEqual(keys.get("fixtures/shots"), 2)
        self.assertEqual(keys.get("texture/x"), 1)

    def test_window_is_respected(self):
        self._commit_new(["n.json"])
        self.assertEqual(ledger.growth(self.repo, days=7)["added"], 1)
        self.assertEqual(ledger.growth(self.repo, days=30)["added"], 2)   # 老件进窗

    def test_same_path_multi_commit_counted_once(self):
        self._commit_new(["dup/one.json"])
        (self.repo / "dup").mkdir(exist_ok=True)
        (self.repo / "dup" / "second.json").write_text("{}", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "second")
        g = ledger.growth(self.repo, days=7)
        self.assertEqual(g["added"], 2)          # one + second，不重复计 one

    def test_bucket_pure(self):
        self.assertEqual(ledger._bucket("a.json"), ledger.ROOT_LEVEL)
        self.assertEqual(ledger._bucket("part/x/x.json"), "part/x")
        self.assertEqual(ledger._bucket("fixtures/shots/deep/x.json"), "fixtures/shots")

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as td:
            g = ledger.growth(Path(td), days=7)
            self.assertFalse(g["ok"])
            self.assertTrue(g["why"])



class TestGrowthAlerts(unittest.TestCase):
    """黄线：单目录 > 300/7 天、根级 > 30/7 天（测试把阈值压小，避免造 300 个文件）。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.repo = Path(self._td.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        self._old = (ledger.GROWTH_DIR_YELLOW_PER_7D, ledger.GROWTH_ROOT_YELLOW_PER_7D)
        ledger.GROWTH_DIR_YELLOW_PER_7D, ledger.GROWTH_ROOT_YELLOW_PER_7D = 3, 3

    def tearDown(self):
        ledger.GROWTH_DIR_YELLOW_PER_7D, ledger.GROWTH_ROOT_YELLOW_PER_7D = self._old
        self._td.cleanup()

    def _commit(self, rels):
        for rel in rels:
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "c")

    def test_dir_and_root_alerts(self):
        self._commit([f"fx/{i}.json" for i in range(4)] + [f"r{i}.json" for i in range(4)])
        g = ledger.growth(self.repo, days=7)
        dirs = {a["dir"] for a in g["alerts"]}
        self.assertIn("fx", dirs)
        self.assertIn(ledger.ROOT_LEVEL, dirs)

    def test_threshold_scales_with_window(self):
        self._commit([f"fx/{i}.json" for i in range(4)])
        self.assertEqual([a["dir"] for a in ledger.growth(self.repo, days=7)["alerts"]], ["fx"])
        self.assertEqual(ledger.growth(self.repo, days=14)["alerts"], [])   # 阈值×2，4 件不够

    def test_under_threshold_no_alert(self):
        self._commit([f"fx/{i}.json" for i in range(3)])
        self.assertEqual(ledger.growth(self.repo, days=7)["alerts"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
