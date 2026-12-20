"""toollint/family-health 的负控（2026-12-13）。

规则 35 的三条判据各自对应一次真实事故；这里造最小违规树，要求每条都报红：
  ① 引导块重复（迁移脚本对已有引导的文件再插一次）
  ② 引导块插在 module docstring 之前（docstring 退化成普通字符串，016 用途列变「—」）
  ③ 合规树不许误报（正控）

为什么值得单测：这条规则此前在 `rulebench` 里**没有负控**——判据写错、永远不命中，
读数也照绿。造一棵 tmp 树是唯一能证伪它的方式。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import toollint  # noqa: E402

BOOT = "import os as _os, sys as _sys   # 族目录引导"


def _family(root: Path, name: str, files: dict) -> Path:
    """造一个族目录：目录里所有文件都以 `<目录名>_` 开头（registry.family_dirs 的判定条件）。"""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    for fname, body in files.items():
        (d / f"{name}_{fname}").write_text(body, encoding="utf-8")
    return d


class FamilyHealthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _family(root, "fam", {
            "dup.py": f'"""x"""\n{BOOT}\n{BOOT}\n',
            "early.py": f'{BOOT}\n"""首句在这里。"""\n',
            "ok.py": f'"""先说用途，再引导。"""\n{BOOT}\nimport sys\n',
            "inner.py": ('"""先说用途。"""\n' + BOOT + "\n\n\n"
                         "def main():\n    import os as _os, sys as _sys\n    return 0\n"),
            "unknown.py": '"""未定义名负控。"""\nprint(family_health_missing_symbol)\n',
        })
        cls.result = toollint.check_family_health(root)

    def test_dup_boot_is_flagged(self):
        self.assertEqual([Path(p).as_posix() for p in self.result["dup_boot"]],
                         ["fam/fam_dup.py"], self.result)

    def test_boot_before_docstring_is_flagged(self):
        self.assertEqual([Path(p).as_posix() for p in self.result["boot_before_doc"]],
                         ["fam/fam_early.py"], self.result)

    def test_all_fixture_files_are_checked(self):
        self.assertEqual(self.result["checked"], 5, self.result)

    def test_actual_flake8_reports_undefined_name(self):
        if find_spec("flake8") is None:
            self.skipTest("flake8 未安装；CI 依赖必须实跑")
        self.assertFalse(self.result["skipped"], self.result)
        lines = self.result["f821"]
        self.assertEqual(len(lines), 1, self.result)
        self.assertIn("fam_unknown.py:2:", lines[0])
        self.assertIn("F821 undefined name 'family_health_missing_symbol'", lines[0])

    def test_live_tree_has_no_docstring_degradation(self):
        """真树守卫：本仓族目录里不许再出现「引导块顶掉 docstring」。

        2026-12-13 实测过一次回退事故：兄弟会话用**旧快照**整文件提交，
        把 10 件已修好的头部又写回 `import os` 在前（`toollint` 只有人手动跑，
        所以当时没人发现）。这条进 testrun 之后，回退会当场红。
        """
        res = toollint.check_family_health(HERE)
        self.assertEqual(res["boot_before_doc"], [], res)
        self.assertEqual(res["dup_boot"], [], res)


class FamilyHealthIncompleteF821Test(unittest.TestCase):
    def test_tool_failure_is_not_a_clean_fact(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _family(root, "fam", {"dup.py": f'"""x"""\n{BOOT}\n{BOOT}\n'})
            for stdout, stderr in (("", "python: No module named flake8"),
                                   ("unreadable wrapper output\n", "")):
                with self.subTest(stdout=stdout, stderr=stderr):
                    cp = subprocess.CompletedProcess([], 1, stdout, stderr)
                    with mock.patch.object(toollint, "run_capture", return_value=cp), \
                            mock.patch.object(toollint, "_facts_get", return_value=None), \
                            mock.patch.object(toollint, "_facts_put") as put:
                        res = toollint.check_family_health(root)
                    self.assertTrue(res["skipped"], res)
                    self.assertEqual([Path(p).as_posix() for p in res["dup_boot"]],
                                     ["fam/fam_dup.py"], res)
                    put.assert_not_called()
                    rc, msg = toollint._tier_verdict("check_family_health", res)
                    self.assertEqual(rc, 1, msg)
                    self.assertIn("跳过", msg)

    def test_partial_output_keeps_attributed_findings_without_caching(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            fam = _family(root, "fam", {"bad.py": "print(missing_name)\n"})
            found = f"{(fam / 'fam_bad.py').resolve()}:1:7: F821 undefined name 'missing_name'"
            unrelated = r"C:\another_tree\bad.py:1:7: F821 undefined name 'other'"
            self.assertEqual(toollint._F821_RE.fullmatch(unrelated).group(1),
                             r"C:\another_tree\bad.py")
            cp = subprocess.CompletedProcess([], 1, found + "\n" + unrelated + "\n", "")
            with mock.patch.object(toollint, "run_capture", return_value=cp), \
                    mock.patch.object(toollint, "_facts_get", return_value=None), \
                    mock.patch.object(toollint, "_facts_put") as put:
                res = toollint.check_family_health(root)
            self.assertEqual(res["f821"], [found], res)
            self.assertTrue(res["skipped"], res)
            self.assertEqual(toollint._tier_verdict("check_family_health", res)[0], 1)
            put.assert_not_called()

    def test_skip_does_not_override_other_confirmed_results(self):
        defaults = {"skipped": "flake8 unavailable", "error": "", "stray": [],
                    "dup_boot": [], "boot_before_doc": [], "f821": [], "checked": 1}
        self.assertEqual(toollint._tier_verdict("check_family_health", defaults)[0], 0)
        for field in ("stray", "boot_before_doc", "f821"):
            with self.subTest(field=field):
                self.assertEqual(toollint._tier_verdict(
                    "check_family_health", dict(defaults, **{field: ["fam/example.py"]}))[0], 1)
        self.assertEqual(toollint._tier_verdict(
            "check_family_health", dict(defaults, error="registry unreadable"))[0], 2)


class SharedFullF821Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.family = _family(self.root, "fam", {
            "bad.py": '"""x."""\ndef one():\n    sibling = 1\ndef two():\n    return sibling\n',
            "ok.py": '"""x."""\nvalue = 1\n',
        })
        (self.family / "__init__.py").write_text("print(init_only_name)\n", encoding="utf-8")
        tests = self.root / "tests"
        tests.mkdir()
        self.other = tests / "other.py"
        self.other.write_text("print(all_only_name)\n", encoding="utf-8")
        get = mock.patch.object(toollint, "_facts_get", return_value=None)
        put = mock.patch.object(toollint, "_facts_put")
        get.start()
        put.start()
        self.addCleanup(get.stop)
        self.addCleanup(put.stop)

    @unittest.skipUnless(os.name != "nt" and find_spec("flake8"), "requires real POSIX Flake8")
    def test_real_full_batch_keeps_independent_scopes_and_findings(self):
        old_family = toollint.check_family_health(self.root)
        old_all = toollint.check_unbound_names(self.root, scope="all")
        self.assertFalse(old_family["skipped"], old_family)
        self.assertEqual(len(old_family["f821"]), 1, old_family)
        self.assertIn("sibling", old_family["f821"][0])
        self.assertEqual(len(old_all), 3, old_all)

        shared = toollint._FullF821Batch(self.root)
        with mock.patch.object(toollint, "run_capture", wraps=toollint.run_capture) as run:
            self.assertEqual(toollint.check_family_health(self.root, full_f821=shared), old_family)
            self.assertEqual(toollint.check_unbound_names(self.root, scope="all", full_f821=shared),
                             old_all)
        run.assert_called_once()

    @unittest.skipUnless(os.name != "nt" and find_spec("flake8"), "requires real POSIX Flake8")
    def test_incomplete_batch_retries_original_scopes(self):
        capture = toollint.run_capture

        def failed_only_if_widened(argv, *args, **kwargs):
            if str(self.other) in argv:
                return subprocess.CompletedProcess(argv, 1, "", "failed combined attempt")
            return capture(argv, *args, **kwargs)

        shared = toollint._FullF821Batch(self.root)
        with mock.patch.object(toollint, "run_capture", side_effect=failed_only_if_widened) as run:
            family = toollint.check_family_health(self.root, full_f821=shared)
            all_hits = toollint.check_unbound_names(self.root, scope="all", full_f821=shared)
        self.assertFalse(family["skipped"], family)
        self.assertEqual(len(family["f821"]), 1, family)  # legacy fallback alone would miss sibling
        self.assertEqual(len(all_hits), 3, all_hits)
        self.assertEqual(run.call_count, 3)  # aborted shared attempt + two original scans

    @unittest.skipUnless(os.name != "nt" and find_spec("flake8"), "requires real POSIX Flake8")
    def test_changed_source_is_rescanned_before_all_scope_verdict(self):
        shared = toollint._FullF821Batch(self.root)
        with mock.patch.object(toollint, "run_capture", wraps=toollint.run_capture) as run:
            toollint.check_family_health(self.root, full_f821=shared)
            self.other.write_text("print(replacement_undefined_name)\n", encoding="utf-8")
            hits = toollint.check_unbound_names(self.root, scope="all", full_f821=shared)
        self.assertTrue(any("replacement_undefined_name" in hit[2] for hit in hits), hits)
        self.assertFalse(any("all_only_name" in hit[2] for hit in hits), hits)
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
