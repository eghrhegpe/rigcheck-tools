"""bypass_log 用例（真 hook 触发，不是手工调函数——提交信息只有 git 写了 COMMIT_EDITMSG 才拿得到）。

钉住四件事：正常提交零写入、SKIP_PRECOMMIT=1 留痕带 staged 数、--no-verify 被补记为 BYPASS、
marker 与父提交对不上也判 BYPASS（并发/改写提交链）。
"""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BL = os.path.join(HERE, "hooks", "bypass_log.py")


def clean_env(extra=None):
    """剥掉继承来的 GIT_*：hook/测试里跑 `git commit` 时，外层 git 会把 GIT_DIR / GIT_INDEX_FILE
    传进来，`git -C tmpdir` 不敌这些环境变量——测试会写进外层仓的索引（实测：外层提交报
    `invalid object ... for 'a.txt'`，因为临时仓的 a.txt 被塞进了外层 index）。"""
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(extra or {})
    return e


def sh_path(p):
    """Windows 路径喂给 sh 钩子时反斜杠会被当转义符吃掉，统一转正斜杠并加引号。"""
    return '"%s"' % Path(p).as_posix()


def mkrepo():
    d = tempfile.mkdtemp()
    g = lambda *a, **k: subprocess.run(a, cwd=d, capture_output=True, text=True,
                                      env=clean_env(), **k)
    g("git", "init", "-q", ".")
    g("git", "config", "user.email", "t@t")
    g("git", "config", "user.name", "t")
    log = os.path.join(d, "skips.log")
    for phase in ("pre-commit", "post-commit"):
        p = os.path.join(d, ".git", "hooks", phase)
        with open(p, "w") as f:
            f.write('#!/bin/sh\nexec %s %s %s --root "$(git rev-parse --show-toplevel)" '
                    '--log %s --session "$PPID"\n'
                    % (sh_path(sys.executable), sh_path(BL), phase.split("-")[0], sh_path(log)))
        os.chmod(p, 0o755)
    Path(d, "a.txt").write_text("1", encoding="utf-8")
    g("git", "add", "a.txt")
    g("git", "commit", "-q", "-m", "init")
    return d, log


class T(unittest.TestCase):
    def setUp(self):
        self.d, self.log = mkrepo()
        self.assertFalse(os.path.exists(self.log), "初始提交不应报绕闸")

    def lines(self):
        return Path(self.log).read_text(encoding="utf-8").splitlines() if os.path.exists(self.log) else []

    def commit(self, msg, skip=False, noverify=False, env=None, amend=False):
        with open(os.path.join(self.d, "a.txt"), "a", encoding="utf-8") as fp:
            fp.write(msg)
        subprocess.run(["git", "add", "a.txt"], cwd=self.d, capture_output=True, env=clean_env())
        e = clean_env(); e.pop("SKIP_PRECOMMIT", None); e.update(env or {})
        if skip:
            e["SKIP_PRECOMMIT"] = "1"
        args = ["git", "commit", "-q", "-m", msg]
        if noverify:
            args.insert(2, "--no-verify")
        if amend:
            args.insert(2, "--amend")
        result = subprocess.run(args, cwd=self.d, capture_output=True, text=True, env=e)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_normal_commit_writes_nothing(self):
        self.commit("正常提交")
        self.assertEqual(self.lines(), [])

    def test_amend_root_and_non_root_writes_nothing(self):
        self.commit("root amend", amend=True)
        self.commit("normal")
        self.commit("non-root amend", amend=True)
        self.assertEqual(self.lines(), [])

    def test_amend_noverify_still_backfilled(self):
        self.commit("normal")
        self.commit("amend without verification", amend=True, noverify=True)
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("BYPASS", self.lines()[0])

    def test_rejected_attempt_does_not_authorize_later_commit(self):
        hook = os.path.join(self.d, ".git", "hooks", "commit-msg")
        with open(hook, "w", encoding="utf-8") as stream:
            stream.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        p = subprocess.run(["git", "commit", "--amend", "-m", "rejected"], cwd=self.d,
                           capture_output=True, env=clean_env())
        self.assertNotEqual(p.returncode, 0)
        p = subprocess.run(["git", "commit", "--amend", "--no-verify", "-m", "not verified"], cwd=self.d,
                           capture_output=True, env=clean_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("BYPASS", self.lines()[0])

    def test_skip_logged_with_subject_and_staged_count(self):
        self.commit("带跳过的提交", skip=True)
        ls = self.lines()
        self.assertEqual(len(ls), 1)
        self.assertTrue(ls[0].startswith("SKIP_PRECOMMIT=1 "), ls[0])
        self.assertIn("带跳过的提交", ls[0])          # 提交标题：证明能拿到 COMMIT_EDITMSG
        self.assertRegex(ls[0], r"staged=1$")

    def test_no_verify_backfilled(self):
        self.commit("绕过闸", noverify=True)
        ls = self.lines()
        self.assertEqual(len(ls), 1)
        self.assertTrue(ls[0].startswith("BYPASS "), ls[0])
        self.assertIn("绕过闸", ls[0])
        self.assertIn("--no-verify", ls[0])

    def test_stale_marker_is_bypass(self):
        self.commit("one")                    # 闸跑过，marker 停在 one 的父
        self.assertEqual(self.lines(), [])
        self.commit("two", noverify=True)     # 第二次没跑 pre
        ls = self.lines()
        self.assertEqual(len(ls), 1)
        self.assertTrue(ls[0].startswith("BYPASS "))
        self.assertIn("无 pre-commit 记录", ls[0])

    def test_iso_timestamp(self):
        self.commit("ts", skip=True)
        ts = self.lines()[0].split()[-2]
        self.assertRegex(ts, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")


    def test_uf_gate_off_recorded_distinctly(self):
        """关单个闸（UF_GATE=0）也要留痕，且**不能**伪装成 SKIP_PRECOMMIT。"""
        self.commit("关台账闸", env={"UF_GATE": "0"})
        ls = self.lines()
        self.assertEqual(len(ls), 1, ls)
        self.assertTrue(ls[0].startswith("GATE-OFF UF_GATE=0 "), ls[0])
        self.assertIn("gate=uf-ledger 台账闸", ls[0])
        self.assertIn("关台账闸", ls[0])
        self.assertRegex(ls[0], r"staged=1$")
        self.assertNotIn("SKIP_PRECOMMIT", ls[0])

    def test_precommit_gate_off_recorded(self):
        self.commit("整体关闸", env={"PRECOMMIT_GATE": "off"})
        ls = self.lines()
        self.assertEqual(len(ls), 1, ls)
        self.assertTrue(ls[0].startswith("GATE-OFF PRECOMMIT_GATE=off "), ls[0])

    def test_two_gates_off_two_lines(self):
        """SKIP 与 UF_GATE 同时关：两行，SKIP 那行仍是老格式。"""
        self.commit("双关", env={"UF_GATE": "0"}, skip=True)
        ls = self.lines()
        self.assertEqual(len(ls), 2, ls)
        self.assertTrue(any(x.startswith("SKIP_PRECOMMIT=1 ") for x in ls), ls)
        self.assertTrue(any(x.startswith("GATE-OFF UF_GATE=0 ") for x in ls), ls)

    def test_gate_on_leaves_no_trace(self):
        """UF_GATE=1（默认值）不算关闭：零写入。"""
        self.commit("闸开着", env={"UF_GATE": "1"})
        self.assertEqual(self.lines(), [])

    def test_term_gate_off_recorded(self):
        """TERM_GATE=off / CLAIMS_GATE=off 也是关闸，同样要留痕。"""
        self.commit("关术语闸", env={"TERM_GATE": "off"})
        self.commit("关结论闸", env={"CLAIMS_GATE": "off"})
        ls = self.lines()
        self.assertEqual(len(ls), 2, ls)
        self.assertTrue(ls[0].startswith("GATE-OFF TERM_GATE=off "), ls[0])
        self.assertTrue(ls[1].startswith("GATE-OFF CLAIMS_GATE=off "), ls[1])


class PrePushT(unittest.TestCase):
    """SKIP_PREPUSH=1 的留痕：此前调 `prepush` 子命令是 argparse 不认的（rc=2 被吞）。"""

    def test_prepush_phase_logs_skip_line(self):
        d, log = mkrepo()
        if os.path.exists(log):
            os.remove(log)
        r = subprocess.run([sys.executable, BL, "prepush", "--root", d, "--log", log],
                           capture_output=True, text=True, env=clean_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        ls = Path(log).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(ls), 1, ls)
        self.assertTrue(ls[0].startswith("SKIP_PREPUSH=1 "), ls[0])
        self.assertIn("init", ls[0])                       # 最近一条提交标题来自 HEAD
        self.assertRegex(ls[0], r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")

    def test_real_pre_push_hook_calls_prepush(self):
        """真钩子端到端：SKIP_PREPUSH=1 git push --dry-run 必须写出 SKIP_PREPUSH 行。"""
        d, log = mkrepo()
        if os.path.exists(log):
            os.remove(log)
        hook = os.path.join(d, ".git", "hooks", "pre-push")
        with open(hook, "w") as f:
            f.write('#!/bin/sh\n[ "${SKIP_PREPUSH:-0}" = "1" ] || exit 0\n'
                    'exec %s %s prepush --root "$(git rev-parse --show-toplevel)" --log %s >/dev/null 2>&1\n'
                    % (sh_path(sys.executable), sh_path(BL), sh_path(log)))
        os.chmod(hook, 0o755)
        bare = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", bare], capture_output=True, env=clean_env())
        subprocess.run(["git", "remote", "add", "origin", bare], cwd=d, capture_output=True, env=clean_env())
        e = clean_env({"SKIP_PREPUSH": "1"})
        subprocess.run(["git", "push", "--dry-run", "origin", "HEAD"], cwd=d,
                       capture_output=True, text=True, env=e)
        ls = Path(log).read_text(encoding="utf-8").splitlines() if os.path.exists(log) else []
        self.assertEqual(len(ls), 1, ls)
        self.assertTrue(ls[0].startswith("SKIP_PREPUSH=1 "), ls[0])


if __name__ == "__main__":
    unittest.main(verbosity=1)
