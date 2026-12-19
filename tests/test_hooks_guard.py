"""hooks_guard 用例：钉住"进库 ≠ 生效"，并钉住 --fix 之后必须重读状态。"""
import os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.lint import hooks_guard as h


def mkrepo(path, versioned=False, executable=True, local=False):
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "init", "-q", path], check=True)
    if versioned:
        d = os.path.join(path, ".githooks"); os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "pre-commit")
        open(f, "w").write("#!/bin/sh\nexit 0\n")
        os.chmod(f, 0o755 if executable else 0o644)
    if local:
        f = os.path.join(path, ".git", "hooks", "pre-commit")
        open(f, "w").write("#!/bin/sh\nexit 0\n")
        os.chmod(f, 0o755)
    return path


class T(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_versioned_not_configured_is_fail(self):
        p = mkrepo(os.path.join(self.root, "r"))
        mkrepo(p, versioned=True)
        d = h.status(p)
        self.assertEqual(d["state"], "VERSIONED_NOT_CONFIGURED")

    def test_fix_makes_it_effective(self):
        p = mkrepo(os.path.join(self.root, "r2"), versioned=True)
        self.assertEqual(h.status(p)["state"], "VERSIONED_NOT_CONFIGURED")
        rows = h.survey(self.root, names=["r2"], do_fix=True)
        self.assertEqual(rows[0]["state"], "VERSIONED_OK")     # 修完必须重读
        rc, out = subprocess.run(["git", "-C", p, "config", "--get", "core.hooksPath"],
                                 capture_output=True, text=True).returncode, ""
        self.assertEqual(rc, 0)

    def test_exec_bit_lost_is_fail_and_fixable(self):
        p = mkrepo(os.path.join(self.root, "r3"), versioned=True, executable=False)
        subprocess.run(["git", "-C", p, "config", "core.hooksPath", ".githooks"], check=True)
        self.assertEqual(h.status(p)["state"], "VERSIONED_NOT_EXECUTABLE")
        h.survey(self.root, names=["r3"], do_fix=True)
        self.assertEqual(h.status(p)["state"], "VERSIONED_OK")

    def test_local_only_is_warn_not_fail(self):
        p = mkrepo(os.path.join(self.root, "r4"), local=True)
        d = h.status(p)
        self.assertEqual(d["state"], "LOCAL_ONLY")
        self.assertNotIn(d["state"], h.FAIL_STATES)

    def test_missing_repo_and_nongit(self):
        os.makedirs(os.path.join(self.root, "plain"))
        self.assertEqual(h.status(os.path.join(self.root, "nope"))["state"], "NOT_A_REPO")
        self.assertEqual(h.status(os.path.join(self.root, "plain"))["state"], "NOT_A_REPO")

    def test_nudge_silent_when_all_ok(self):
        mkrepo(os.path.join(self.root, "ok1"), versioned=True)
        subprocess.run(["git", "-C", os.path.join(self.root, "ok1"),
                        "config", "core.hooksPath", ".githooks"], check=True)
        self.assertEqual(h.nudge(self.root), [])

    def test_nudge_names_unconfigured_repo(self):
        mkrepo(os.path.join(self.root, "r2"), versioned=True)
        self.assertEqual(h.nudge(self.root, ["r2"]), ["r2"])

    def test_nudge_ignores_warn_states(self):
        mkrepo(os.path.join(self.root, "local"), local=True)      # LOCAL_ONLY
        os.makedirs(os.path.join(self.root, "plain"))              # NOT_A_REPO
        self.assertEqual(h.nudge(self.root), [])                   # 噪声态不提示

    def test_rc_only_counts_fail(self):
        os.makedirs(os.path.join(self.root, "x"))
        rows = [{"name": "a", "state": "NONE", "why": ""},
                {"name": "b", "state": "LOCAL_ONLY", "why": ""}]
        self.assertEqual(h.report(rows, stream=open(os.devnull, "w")), 0)
        rows.append({"name": "c", "state": "VERSIONED_NOT_CONFIGURED", "why": ""})
        self.assertEqual(h.report(rows, stream=open(os.devnull, "w")), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
