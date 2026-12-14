"""bypass_log 用例（真 hook 触发，不是手工调函数——提交信息只有 git 写了 COMMIT_EDITMSG 才拿得到）。

钉住四件事：正常提交零写入、SKIP_PRECOMMIT=1 留痕带 staged 数、--no-verify 被补记为 BYPASS、
marker 与父提交对不上也判 BYPASS（并发/改写提交链）。
"""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BL = os.path.join(HERE, "hooks", "bypass_log.py")


def clean_env(extra=None):
    """剥掉继承来的 GIT_*：hook/测试里跑 `git commit` 时，外层 git 会把 GIT_DIR / GIT_INDEX_FILE
    传进来，`git -C tmpdir` 不敌这些环境变量——测试会写进外层仓的索引（实测：外层提交报
    `invalid object ... for 'a.txt'`，因为临时仓的 a.txt 被塞进了外层 index）。"""
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update(extra or {})
    return e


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
                    '--log "%s"\n' % (sys.executable, BL, phase.split("-")[0], log))
        os.chmod(p, 0o755)
    open(os.path.join(d, "a.txt"), "w").write("1")
    g("git", "add", "a.txt")
    g("git", "commit", "-q", "-m", "init")
    return d, log


class T(unittest.TestCase):
    def setUp(self):
        self.d, self.log = mkrepo()
        # init 那次已经过一遍 hook：marker 指向 init 的父（空），post 判定 BYPASS 属预期噪声，先清掉
        if os.path.exists(self.log):
            os.remove(self.log)

    def lines(self):
        return open(self.log).read().splitlines() if os.path.exists(self.log) else []

    def commit(self, msg, skip=False, noverify=False, env=None):
        open(os.path.join(self.d, "a.txt"), "a").write(msg)
        subprocess.run(["git", "add", "a.txt"], cwd=self.d, capture_output=True, env=clean_env())
        e = clean_env(); e.pop("SKIP_PRECOMMIT", None); e.update(env or {})
        if skip:
            e["SKIP_PRECOMMIT"] = "1"
        args = ["git", "commit", "-q", "-m", msg]
        if noverify:
            args.insert(2, "--no-verify")
        subprocess.run(args, cwd=self.d, capture_output=True, text=True, env=e)

    def test_normal_commit_writes_nothing(self):
        self.commit("正常提交")
        self.assertEqual(self.lines(), [])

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
