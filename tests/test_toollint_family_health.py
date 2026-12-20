"""toollint/family-health 的负控（2026-12-13）。

规则 35 的三条判据各自对应一次真实事故；这里造最小违规树，要求每条都报红：
  ① 引导块重复（迁移脚本对已有引导的文件再插一次）
  ② 引导块插在 module docstring 之前（docstring 退化成普通字符串，016 用途列变「—」）
  ③ 合规树不许误报（正控）

为什么值得单测：这条规则此前在 `rulebench` 里**没有负控**——判据写错、永远不命中，
读数也照绿。造一棵 tmp 树是唯一能证伪它的方式。
"""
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


if __name__ == "__main__":
    unittest.main()
