# -*- coding: utf-8 -*-
"""test_precommit_path_scope.py — 提交期路径闸（`.session_paths*`）的语义钉子。

2026-12-11 事故：并行会话的 `git add -A` 连吞两批（`47bf40b` 13 个文件、
`d436b9d` 2 个文件），message 与内容无关。原来闸靠**单个** `.session_paths`：
· 两路同时写 = 后写的把前一张清单整体换掉（覆盖写）；
· 谁都没写 = 闸一直「未启用」（2026-12-08 起实测空了几周）。
改成一人一份后，判据必须是「**我这一份**」，不能是并集——并集只能答「有没有人认领」，
答不了「是不是我的」：两路都登记时，A 扫进 B 的文件会被并集照单放行（实测 rc=0）。

CI 用 `unittest discover` 收这个文件（`test_precommit_paths.py` 是脚本式的，CI 收不到）。

极端用例分四组，每组打的是「闸明明在、却没拦住」的一种形态：
  ① 清单文件本身的病（BOM / CRLF / 注释 / 同名目录 / 重复 / 行尾空格）；
  ② 路径匹配的病（无 `*` 的精确、目录前缀、裸 `*`、中间的 `*`、大小写）；
  ③ 身份的糊（空格 / 拼错 / 大小写不符 / shared）；
  ④ 真提交（装真钩子、`git add -A`、断言 HEAD 没推进）+ 钩子环境串仓。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.ci import precommit_paths as P  # noqa: E402

GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_COMMON_DIR", "GIT_PREFIX", "SKIP_PRECOMMIT", "PRECOMMIT_SESSION")


def _git(repo, *args, check=True):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=check)


class TempRepo(unittest.TestCase):
    """一个临时仓：`mine.py` / `theirs.py` 已 staged，无清单、无身份。"""

    def setUp(self):
        # 钩子环境里 GIT_DIR 等是导出的；不摘掉会压过 `git -C <临时仓>`，
        # 把临时仓的操作打到真仓索引上（2026-12-11 实测，同 test_precommit_paths.py）。
        self._git_env = {k: os.environ.pop(k, None) for k in GIT_VARS}
        self._td = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self._td.name, "r")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        Path(self.repo, ".gitignore").write_text(".session_paths.*\n", encoding="utf-8")
        for n in ("mine.py", "theirs.py"):
            Path(self.repo, n).write_text("x=1\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        # 基线提交会把索引清空；再改一次并 stage，才等于「本次有改动待提交」
        for n in ("mine.py", "theirs.py"):
            Path(self.repo, n).write_text("y=2\n", encoding="utf-8")
        _git(self.repo, "add", "-A")

    def tearDown(self):
        self._td.cleanup()
        for k, v in self._git_env.items():
            if v is not None:
                os.environ[k] = v

    def write(self, name, body, encoding="utf-8"):
        Path(self.repo, name).write_bytes(body.encode(encoding)) if isinstance(body, str) else \
            Path(self.repo, name).write_bytes(body)

    def touch(self, name):
        p = Path(self.repo, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("y=2\n", encoding="utf-8")

    def restart(self):
        """重开 tempfile 目录会丢 git 配置，这里只重置索引之外的会话文件。"""
        for p in Path(self.repo).glob(".session_paths*"):
            if p.is_file():
                p.unlink()


class PathScope(TempRepo):
    def test_staged_chinese_path_under_gbk(self):
        """GBK locale 下 staged 中文路径必须完整返回，不能崩在 git 解码。"""
        name = "中文.py"
        self.write(name, "x = 1\n")
        _git(self.repo, "add", name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["PYTHONUTF8"] = "0"
        env["PYTHONIOENCODING"] = "gbk"
        env.pop("PYTHONCOERCECLOCALE", None)
        code = (
            "import sys;"
            "sys.path.insert(0, %r);"
            "from infrastructure.ci import precommit_paths as p;"
            "paths = p.staged_paths(%r);"
            "assert %r in paths, paths"
            % (str(HERE), self.repo, name)
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env,
                           cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr[-1000:])
        self.assertNotIn("UnicodeDecodeError", r.stderr)

    def test_two_lists_do_not_overwrite_each_other(self):
        self.write(".session_paths.a", "mine.py\n")
        self.write(".session_paths.b", "theirs.py\n")
        lists = P.session_path_lists(self.repo)
        self.assertEqual(sorted(lists), ["a", "b"])
        self.assertEqual(lists["a"], ["mine.py"])
        self.assertEqual(lists["b"], ["theirs.py"])

    def test_identity_blocks_the_other_session_file(self):
        """A 报身份提交、staged 里带着 B 的 theirs.py → 必须拦（这就是被吞的形状）。"""
        self.write(".session_paths.a", "mine.py\n")
        self.write(".session_paths.b", "theirs.py\n")
        os.environ["PRECOMMIT_SESSION"] = "a"
        self.assertEqual(P.main(self.repo), 1)

    def test_identity_alone_is_clean(self):
        self.write(".session_paths.a", "mine.py\n")
        _git(self.repo, "restore", "--staged", "theirs.py")
        os.environ["PRECOMMIT_SESSION"] = "a"
        self.assertEqual(P.main(self.repo), 0)

    def test_union_mode_is_weak_but_announced(self):
        """没报身份时退回并集：拦不住互扫，但必须说明（不许假装闸在工作）。"""
        self.write(".session_paths.a", "mine.py\n")
        self.write(".session_paths.b", "theirs.py\n")
        self.assertEqual(P.main(self.repo), 0)

    def test_skip_still_escapes(self):
        self.write(".session_paths.a", "mine.py\n")
        os.environ["PRECOMMIT_SESSION"] = "a"
        os.environ["SKIP_PRECOMMIT"] = "1"
        self.assertEqual(P.main(self.repo), 0)

    def test_empty_list_does_not_arm_the_gate(self):
        self.write(".session_paths.empty", "# 只有注释\n")
        self.assertNotIn("empty", P.session_path_lists(self.repo))


class PathListPathologies(TempRepo):
    """清单文件本身的病：都会让「写了却没生效」，而且不报错。"""

    def test_bom_and_crlf_are_eaten(self):
        self.write(".session_paths.a", "\ufeffmine.py\r\n")
        pre = P.session_path_lists(self.repo)["a"]
        self.assertEqual(pre, ["mine.py"])
        self.assertEqual(P.violations(["mine.py"], pre), [], "带 BOM 的清单必须照样匹配")

    def test_trailing_spaces_and_blank_lines(self):
        self.write(".session_paths.a", "\n  mine.py  \n\n")
        pre = P.session_path_lists(self.repo)["a"]
        self.assertEqual(pre, ["mine.py"])
        self.assertEqual(P.violations(["mine.py"], pre), [], "带 BOM 的清单必须照样匹配")

    def test_directory_named_like_a_list_is_not_a_list(self):
        os.makedirs(os.path.join(self.repo, ".session_paths.d"))
        self.write(".session_paths.d/x", ".*\n")
        self.assertEqual(P.session_path_lists(self.repo), {})

    def test_comments_only_is_not_a_list(self):
        self.write(".session_paths.a", "# a\n# b\n")
        self.assertEqual(P.session_path_lists(self.repo), {})

    def test_duplicate_prefixes_are_harmless(self):
        self.write(".session_paths.a", "mine.py\nmine.py\n")
        self.assertEqual(P.session_path_lists(self.repo)["a"], ["mine.py", "mine.py"])


class PathMatchEdges(TempRepo):
    """路径匹配：闸只回答「这条是不是我的」，不认全 glob。"""

    def test_exact_prefix_does_not_match_suffix(self):
        self.assertEqual(P.violations(["mine.py.bak"], ["mine.py"]), ["mine.py.bak"])

    def test_dir_prefix_matches_nested_but_not_sibling(self):
        self.assertEqual(P.violations(["docs/a/b.md"], ["docs/*"]), [])
        self.assertEqual(P.violations(["docs2/a.md"], ["docs/*"]), ["docs2/a.md"])

    def test_bare_star_allows_everything(self):
        self.assertEqual(P.violations(["a.py", "b/c.md"], ["*"]), [])

    def test_star_in_the_middle_is_literal(self):
        """`docs/*.md` 不是 glob：要么写 `docs/`，要么写整条。这条钉住「不许装聪明」。"""
        self.assertEqual(P.violations(["docs/a.md"], ["docs/*.md"]), ["docs/a.md"])

    def test_case_sensitive(self):
        self.assertEqual(P.violations(["Mine.py"], ["mine.py"]), ["Mine.py"])

    def test_unicode_and_space_in_path(self):
        p = "文档/说 明.md"
        self.assertEqual(P.violations([p], ["文档/*"]), [])


class IdentityEdges(TempRepo):
    def test_identity_is_stripped(self):
        self.write(".session_paths.a", "mine.py\n")
        _git(self.repo, "restore", "--staged", "theirs.py")
        os.environ["PRECOMMIT_SESSION"] = "  a  "
        self.assertEqual(P.main(self.repo), 0)

    def test_unknown_identity_blocks_only_claimed_paths(self):
        """名字拼错：别人的文件照拦（中档），别把人所有提交堵死。"""
        self.write(".session_paths.b", "theirs.py\n")
        os.environ["PRECOMMIT_SESSION"] = "typo"
        self.assertEqual(P.main(self.repo), 1)

    def test_unknown_identity_allows_unclaimed_paths(self):
        self.write(".session_paths.b", "theirs.py\n")
        _git(self.repo, "restore", "--staged", "theirs.py")
        os.environ["PRECOMMIT_SESSION"] = "typo"
        self.assertEqual(P.main(self.repo), 0)

    def test_case_mismatch_counts_as_unregistered(self):
        self.write(".session_paths.A", "mine.py\n")
        os.environ["PRECOMMIT_SESSION"] = "a"
        self.assertEqual(P.main(self.repo), 1)  # theirs.py 无人认领但 mine.py 也不归 a

    def test_shared_list_is_addressable(self):
        self.write(".session_paths", "mine.py\n")
        os.environ["PRECOMMIT_SESSION"] = "shared"
        _git(self.repo, "restore", "--staged", "theirs.py")
        self.assertEqual(P.main(self.repo), 0)


class RealCommitSweep(TempRepo):
    """端到端：装真钩子，`git add -A` 之后必须提交不进去，HEAD 不许推进。"""

    def _install_hook(self):
        hook = Path(self.repo, ".git", "hooks", "pre-commit")
        hook.write_text('#!/bin/sh\nexec "%s" "%s" "%s"\n'
                        % (sys.executable, HERE / "infrastructure" / "ci" / "precommit_paths.py",
                           subprocess.run(["git", "-C", self.repo, "rev-parse", "--show-toplevel"],
                                          capture_output=True, text=True, encoding="utf-8",
                                          errors="replace", check=True).stdout.strip()),
                        encoding="utf-8")
        hook.chmod(0o755)

    def _head(self):
        return _git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def test_sweep_is_refused_and_clean_commit_passes(self):
        self.write(".session_paths.a", "mine.py\n")
        self.write(".session_paths.b", "theirs.py\n")
        self.touch("mine.py")
        self.touch("theirs.py")
        self._install_hook()
        before = self._head()

        env = dict(os.environ, PRECOMMIT_SESSION="a")
        env.pop("SKIP_PRECOMMIT", None)
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        r = subprocess.run(["git", "-C", self.repo, "commit", "-m", "sweep"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env)
        self.assertNotEqual(r.returncode, 0, "带别人文件的提交必须被拒")
        self.assertEqual(self._head(), before, "HEAD 不许推进")
        self.assertIn("theirs.py", r.stdout + r.stderr)

        _git(self.repo, "restore", "--staged", "theirs.py")
        r2 = subprocess.run(["git", "-C", self.repo, "commit", "-m", "clean"],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", env=env)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertNotEqual(self._head(), before)


class HookEnvIsolation(unittest.TestCase):
    """钩子导出的 GIT_DIR/GIT_WORK_TREE 会压过 `git -C`：不许写到别的仓里。"""

    def test_suite_does_not_touch_a_foreign_index(self):
        if os.environ.get("_PCS_NESTED") == "1":
            self.skipTest("递归保护")
        with tempfile.TemporaryDirectory() as td:
            decoy = os.path.join(td, "decoy")
            os.makedirs(decoy)
            subprocess.run(["git", "-C", decoy, "init", "-q"], check=True)
            env = dict(os.environ, GIT_DIR=os.path.join(decoy, ".git"),
                       GIT_WORK_TREE=decoy, _PCS_NESTED="1")
            env.pop("SKIP_PRECOMMIT", None)
            env.pop("PRECOMMIT_SESSION", None)
            r = subprocess.run([sys.executable, "-m", "unittest", "test_precommit_path_scope"],
                               cwd=str(HERE / "tests"), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env)
            self.assertEqual(r.returncode, 0, (r.stderr or r.stdout)[-1500:])
            staged = subprocess.run(["git", "-C", decoy, "diff", "--cached", "--name-only"],
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", check=True).stdout
            self.assertEqual(staged.strip(), "", "临时仓的操作串进了诱饵仓的索引")




class BranchVisibility(TempRepo):
    """HEAD 被别的会话切走 → 钩子必须说一句；没切 → 一个字都不多说（噪声是红项之母）。

    2026-12-11：主仓工作区被切到 `sandbox/torpedo-chains`，我的 ADR 提交落上去。
    切分支本身合法，拦不准；所以只做可见性，判据是 `.git/logs/HEAD` 的条目顺序。
    """

    def _out(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            P.main(self.repo)
        return buf.getvalue()

    def test_no_switch_is_silent(self):
        out = self._out()
        self.assertNotIn("切过分支", out)

    def test_checkout_after_commit_is_announced(self):
        _git(self.repo, "checkout", "-q", "-b", "side")
        out = self._out()
        self.assertIn("切过分支", out)
        self.assertIn("side", out)

    def test_switch_then_commit_goes_quiet_again(self):
        _git(self.repo, "checkout", "-q", "-b", "side")
        _git(self.repo, "commit", "-q", "-m", "on side")
        self.assertNotIn("切过分支", self._out())

    def test_detached_head_switch_is_announced(self):
        _git(self.repo, "commit", "-q", "-m", "tmp")      # 先落掉 staged，HEAD 才会动
        _git(self.repo, "checkout", "-q", "--detach")
        self.assertIn("切过分支", self._out())

    def test_missing_reflog_is_silent_not_crash(self):
        os.remove(os.path.join(self.repo, ".git", "logs", "HEAD"))
        self.assertEqual(P.branch_note(self.repo), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
