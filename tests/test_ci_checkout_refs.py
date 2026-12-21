"""Git snapshot replay and attestation, including negative controls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import ci_checkout_refs as ci
from proc_io import git_argv, run_capture, write_json
from toollint import _diff_py, _new_py_all


class CheckoutRefs(unittest.TestCase):
    def test_floating_inputs_resolve_once_and_manual_refs_do_not_resolve(self):
        manual = dict(zip(ci.EXTERNAL, (x * 40 for x in "abcd")))
        with patch.object(ci, "remote_head", side_effect=lambda role: manual[role]) as lookup:
            with tempfile.TemporaryDirectory() as t:
                with patch("builtins.print"):
                    self.assertEqual(ci.plan({}, "e" * 40, lock_path=Path(t) / "absent.lock"),
                                     {**manual, "tools": "e" * 40})
            self.assertEqual(lookup.call_count, 4)
        with patch.object(ci, "remote_head", side_effect=AssertionError) as lookup:
            self.assertEqual(ci.plan(manual, "e" * 40), {**manual, "tools": "e" * 40})
            lookup.assert_not_called()
            with self.assertRaisesRegex(ValueError, "all four"):
                ci.plan({"docs": "a" * 40}, "e" * 40)
            smaller = {**manual, "assets": "refs/heads/master"}
            with self.assertRaisesRegex(ValueError, "assets"):
                ci.plan(smaller, "e" * 40)

    def test_locked_inputs_never_touch_the_network(self):
        manual = dict(zip(ci.EXTERNAL, (x * 40 for x in "abcd")))
        with tempfile.TemporaryDirectory() as t:
            lock = ci.write_lock(manual, Path(t) / "ci_inputs.lock")
            with patch.object(ci, "remote_head", side_effect=AssertionError) as lookup:
                self.assertEqual(ci.plan({}, "e" * 40, lock_path=lock),
                                 {**manual, "tools": "e" * 40})
                lookup.assert_not_called()
            self.assertEqual(ci.load_lock(lock), manual)

    def test_schedule_floats_remote_heads_and_reports_drift_against_lock(self):
        manual = dict(zip(ci.EXTERNAL, (x * 40 for x in "abcd")))
        moved = {**manual, "docs": "f" * 40}
        with tempfile.TemporaryDirectory() as t:
            lock = ci.write_lock(manual, Path(t) / "ci_inputs.lock")
            with patch.object(ci, "remote_head", side_effect=lambda role: moved[role]) as lookup:
                with patch("builtins.print") as pr:
                    refs = ci.plan({}, "e" * 40, event="schedule", lock_path=lock)
                    printed = " ".join(str(c.args[0]) for c in pr.call_args_list if c.args)
            self.assertEqual(refs, {**moved, "tools": "e" * 40})
            self.assertEqual(lookup.call_count, 4)
            self.assertIn("跨仓漂移", printed)
            self.assertIn("docs lock=aaaa", printed)
            self.assertIn("remote=ffff", printed)
            self.assertNotIn("reports lock=", printed)

    def test_invalid_lock_is_rejected_instead_of_silently_floating(self):
        import json
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "ci_inputs.lock"
            p.write_text(json.dumps({"schema": ci.LOCK_SCHEMA, "docs": "a" * 40}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reports"):
                ci.load_lock(p)
            p.write_text(json.dumps({"schema": "other/v0",
                                     **{r: "a" * 40 for r in ci.EXTERNAL}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "schema"):
                ci.load_lock(p)

    def test_remote_head_retries_transient_failure(self):
        import subprocess
        calls = []

        def flaky(*args):
            calls.append(args)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired("git", 45)
            return "a" * 40 + "\tHEAD"

        with patch.object(ci, "git", side_effect=flaky), patch("time.sleep"):
            self.assertEqual(ci.remote_head("docs"), "a" * 40)
        self.assertEqual(len(calls), 2)
        with patch.object(ci, "git", side_effect=subprocess.TimeoutExpired("git", 45)), \
                patch("time.sleep"):
            with self.assertRaisesRegex(ValueError, "已尝试 3 次"):
                ci.remote_head("docs")

    def test_record_rejects_wrong_sha_and_missing_nested_repo(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, env, clear=True):
            root = Path(t)
            docs = root / "main"
            docs.mkdir()
            subprocess.run(["git", "init", "-q", str(docs)], check=True)
            git = ["git", "-C", str(docs)]
            subprocess.run([*git, "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                            "commit", "--allow-empty", "-qm", "fixture"], check=True)
            head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            self.assertEqual(ci.attest(root, {"docs": head})["repositories"]["docs"]["sha"], head)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                ci.attest(root, {"docs": "b" * 40})
            (docs / "_rigcheck").mkdir()
            with self.assertRaisesRegex(ValueError, "wrong Git repository"):
                ci.attest(root, {"tools": head})


class LintBaseline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q", "-b", "master")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.initial = self.commit("initial.txt")

    def git(self, *args):
        return ci.git("-C", self.repo, *args)

    def commit(self, path):
        (self.repo / path).write_text("pass\n", encoding="utf-8")
        self.git("add", path)
        self.git("commit", "-qm", path)
        return self.git("rev-parse", "HEAD")

    def baseline(self, event, head, payload):
        env = dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_SHA=head)
        if payload is not None:
            event_path = self.repo / "event.json"
            write_json(event_path, {"after": head, **payload} if event == "push" else payload)
            env["GITHUB_EVENT_PATH"] = str(event_path)
        return run_capture(
            [sys.executable, str(Path(ci.__file__).resolve()), "lint-base"],
            cwd=self.repo, env=env,
        )

    def test_push_uses_entire_event_range_even_when_master_advances(self):
        first = self.commit("first.py")
        head = self.commit("second.py")
        newer = self.commit("later.py")
        self.git("update-ref", "refs/remotes/origin/master", newer)
        self.git("checkout", "--detach", head)
        self.assertEqual(_diff_py(self.repo, newer)[0], [])
        self.assertEqual(_diff_py(self.repo, first)[0], ["second.py"])
        result = self.baseline("push", head, {"before": self.initial})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), self.initial)
        self.assertEqual(_diff_py(self.repo, result.stdout.strip())[0], ["first.py", "second.py"])

    def test_pull_request_compares_the_merge_tree_against_event_base(self):
        self.git("switch", "-qc", "change", self.initial)
        pr_head = self.commit("proposal.py")
        self.git("switch", "-q", "master")
        base = self.commit("base_only.py")
        self.git("merge", "-qm", "merge", "--no-ff", "change")
        merge = self.git("rev-parse", "HEAD")
        result = self.baseline("pull_request", merge, {"pull_request": {"base": {"sha": base}}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), base)
        self.assertEqual(_diff_py(self.repo, result.stdout.strip())[0], ["proposal.py"])
        self.assertNotEqual(self.baseline("pull_request", merge,
                                         {"pull_request": {"base": {"sha": pr_head}}}).returncode, 0)

    def test_manual_and_schedule_use_first_parent(self):
        head = self.commit("tip.py")
        for event in ("workflow_dispatch", "schedule"):
            with self.subTest(event=event):
                result = self.baseline(event, head, None)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), self.initial)

    def test_docs_only_push_has_a_valid_empty_python_diff(self):
        head = self.commit("readme.md")
        result = self.baseline("push", head, {"before": self.initial})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_diff_py(self.repo, result.stdout.strip())[0], [])

    def test_invalid_or_unavailable_range_cannot_be_green(self):
        self.git("switch", "-qc", "other")
        other = self.commit("other.py")
        self.git("switch", "-q", "master")
        head = self.commit("tip.py")
        for payload in ({}, {"before": "0" * 40}, {"before": "a" * 40},
                        {"before": other}, {"before": head},
                        {"before": self.initial, "after": "0" * 40}):
            with self.subTest(payload=payload):
                result = self.baseline("push", head, payload)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
        self.assertEqual(self.baseline("push", other, {"before": self.initial}).returncode, 2)
        with self.assertRaises(subprocess.CalledProcessError):
            _diff_py(self.repo, "invalid-rev")
        with self.assertRaises(subprocess.CalledProcessError):
            _new_py_all(self.repo, "invalid-rev")

    def test_failed_hunk_query_is_not_an_empty_hunk(self):
        head = self.commit("tip.py")
        with patch("toollint.run_capture", side_effect=[
            run_capture(git_argv(self.repo, "diff", "--name-status", "-z", self.initial, head)),
            subprocess.CalledProcessError(128, "git diff"),
        ]) as capture:
            with self.assertRaises(subprocess.CalledProcessError):
                _diff_py(self.repo, self.initial)
        self.assertTrue(capture.call_args.kwargs["check"])


if __name__ == "__main__":
    unittest.main()
