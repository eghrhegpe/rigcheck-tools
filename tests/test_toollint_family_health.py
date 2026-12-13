"""toollint/family-health 的负控（2026-12-13）。

规则 35 的三条判据各自对应一次真实事故；这里造最小违规树，要求每条都报红：
  ① 引导块重复（迁移脚本对已有引导的文件再插一次）
  ② 引导块插在 module docstring 之前（docstring 退化成普通字符串，016 用途列变「—」）
  ③ 合规树不许误报（正控）

为什么值得单测：这条规则此前在 `rulebench` 里**没有负控**——判据写错、永远不命中，
读数也照绿。造一棵 tmp 树是唯一能证伪它的方式。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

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
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_dup_boot_is_flagged(self):
        _family(self.root, "fam", {"dup.py": f'"""x"""\n{BOOT}\n{BOOT}\n'})
        res = toollint.check_family_health(self.root)
        self.assertEqual(res["dup_boot"], ["fam/fam_dup.py"], res)

    def test_boot_before_docstring_is_flagged(self):
        _family(self.root, "fam", {"early.py": f'{BOOT}\n"""首句在这里。"""\n'})
        res = toollint.check_family_health(self.root)
        self.assertEqual(res["boot_before_doc"], ["fam/fam_early.py"], res)

    def test_clean_family_has_no_findings(self):
        _family(self.root, "fam", {"ok.py": '"""先说用途，再引导。"""\n' + BOOT + "\nimport sys\n"})
        res = toollint.check_family_health(self.root)
        self.assertEqual((res["dup_boot"], res["boot_before_doc"]), ([], []), res)
        self.assertGreaterEqual(res["checked"], 1, res)

    def test_indented_boot_is_not_dup(self):
        """函数内的自包含引导（4 空格缩进）不算重复——2026-12-12 实测 4 件都是合法写法。"""
        body = ('"""先说用途。"""\n' + BOOT + "\n\n\n"
                "def main():\n    import os as _os, sys as _sys\n    return 0\n")
        _family(self.root, "fam", {"inner.py": body})
        res = toollint.check_family_health(self.root)
        self.assertEqual(res["dup_boot"], [], res)

    def test_live_tree_has_no_docstring_degradation(self):
        """真树守卫：本仓族目录里不许再出现「引导块顶掉 docstring」。

        2026-12-13 实测过一次回退事故：兄弟会话用**旧快照**整文件提交，
        把 10 件已修好的头部又写回 `import os` 在前（`toollint` 只有人手动跑，
        所以当时没人发现）。这条进 testrun 之后，回退会当场红。
        """
        res = toollint.check_family_health(HERE)
        self.assertEqual(res["boot_before_doc"], [], res)
        self.assertEqual(res["dup_boot"], [], res)


if __name__ == "__main__":
    unittest.main()
