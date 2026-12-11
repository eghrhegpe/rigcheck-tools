# -*- coding: utf-8 -*-
"""test_precommit_path_scope.py — 提交期路径闸（`.session_paths*`）的语义钉子。

2026-12-11 事故：并行会话的 `git add -A` 连吞两批（`47bf40b` 13 个文件、
`d436b9d` 2 个文件），message 与内容无关。原来闸靠**单个** `.session_paths`：
· 两路同时写 = 后写的把前一张清单整体换掉（覆盖写）；
· 谁都没写 = 闸一直「未启用」（2026-12-08 起实测空了几周）。
改成一人一份后，判据必须是「**我这一份**」，不能是并集——并集只能答「有没有人认领」，
答不了「是不是我的」：两路都登记时，A 扫进 B 的文件会被并集照单放行（实测 rc=0）。

CI 用 `unittest discover` 收这个文件（`test_precommit_paths.py` 是脚本式的，CI 收不到）。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import precommit_paths as P  # noqa: E402


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)


class PathScope(unittest.TestCase):
    def setUp(self):
        # 钩子环境里 GIT_DIR 等是导出的；不摘掉会压过 `git -C <临时仓>`，
        # 把临时仓的操作打到真仓索引上（2026-12-11 实测，同 test_precommit_paths.py）。
        self._git_env = {}
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                  "GIT_COMMON_DIR", "GIT_PREFIX"):
            self._git_env[k] = os.environ.pop(k, None)
        self._td = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self._td.name, "r")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        for n in ("mine.py", "theirs.py"):
            Path(self.repo, n).write_text("x=1\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        self._env = {k: os.environ.get(k) for k in ("SKIP_PRECOMMIT", "PRECOMMIT_SESSION")}
        for k in self._env:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._td.cleanup()
        for k, v in self._git_env.items():
            if v is not None:
                os.environ[k] = v

    def _write(self, name, body):
        Path(self.repo, name).write_text(body, encoding="utf-8")

    def test_two_lists_do_not_overwrite_each_other(self):
        self._write(".session_paths.a", "mine.py\n")
        self._write(".session_paths.b", "theirs.py\n")
        lists = P.session_path_lists(self.repo)
        self.assertEqual(sorted(lists), ["a", "b"])
        self.assertEqual(lists["a"], ["mine.py"])
        self.assertEqual(lists["b"], ["theirs.py"])

    def test_identity_blocks_the_other_session_file(self):
        """A 报身份提交、staged 里带着 B 的 theirs.py → 必须拦（这就是被吞的形状）。"""
        self._write(".session_paths.a", "mine.py\n")
        self._write(".session_paths.b", "theirs.py\n")
        os.environ["PRECOMMIT_SESSION"] = "a"
        self.assertEqual(P.main(self.repo), 1)

    def test_identity_alone_is_clean(self):
        self._write(".session_paths.a", "mine.py\n")
        _git(self.repo, "rm", "--cached", "-q", "theirs.py")  # 无 HEAD 时 restore --staged 不可用
        os.environ["PRECOMMIT_SESSION"] = "a"
        self.assertEqual(P.main(self.repo), 0)

    def test_union_mode_is_weak_but_announced(self):
        """没报身份时退回并集：拦不住互扫，但必须说明（不许假装闸在工作）。"""
        self._write(".session_paths.a", "mine.py\n")
        self._write(".session_paths.b", "theirs.py\n")
        self.assertEqual(P.main(self.repo), 0)

    def test_skip_still_escapes(self):
        self._write(".session_paths.a", "mine.py\n")
        os.environ["PRECOMMIT_SESSION"] = "a"
        os.environ["SKIP_PRECOMMIT"] = "1"
        self.assertEqual(P.main(self.repo), 0)

    def test_empty_list_does_not_arm_the_gate(self):
        self._write(".session_paths.empty", "# 只有注释\n")
        self.assertNotIn("empty", P.session_path_lists(self.repo))


if __name__ == "__main__":
    unittest.main(verbosity=2)
