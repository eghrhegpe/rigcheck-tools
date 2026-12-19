"""docs_pointer_fix 的测试：只改确实搬走的模块，别把根上还在的、reports/ 的改坏。"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from infrastructure.docs import docs_pointer_fix as D


class TableTest(unittest.TestCase):
    def test_only_moved_modules(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"],
                        ["git", "config", "user.name", "t"]):
                subprocess.run(cmd, cwd=r, check=True)
            (r / "stay.py").write_text("x=1\n", encoding="utf-8")
            (r / "fam").mkdir()
            (r / "fam" / "gone.py").write_text("x=1\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=r, check=True)
            subprocess.run(["git", "commit", "-qm", "c"], cwd=r, check=True)
            t = D.table(r)
            self.assertEqual(t, {"gone.py": "fam/gone.py"})


class RewriteTest(unittest.TestCase):
    moved = {"gone.py": "fam/gone.py"}

    def test_prefixed_and_bare(self):
        s = "跑 `_rigcheck/gone.py` 与 `gone.py`，别碰 `_rigcheck/stay.py`。"
        out = D.rewrite(s, self.moved)
        self.assertEqual(out, "跑 `_rigcheck/fam/gone.py` 与 `fam/gone.py`，别碰 `_rigcheck/stay.py`。")

    def test_reports_path_untouched(self):
        s = "_rigcheck/reports/uv/x_uv.json"
        self.assertEqual(D.rewrite(s, self.moved), s)

    def test_stale_lists_only_moved(self):
        self.assertEqual(D.stale("a gone.py b stay.py", self.moved), ["gone.py"])
        self.assertEqual(D.stale("stay.py", self.moved), [])


class AutoBlockTest(unittest.TestCase):
    """生成块里的文件名是标签列，不是路径：既不报也不改（过期由 table --check 管）。"""

    def test_generated_block_is_ignored(self):
        """真约定是 `<!-- /auto -->`（收尾不带名字）。旧测试写 `/auto:name`，
        于是测试绿、仓库里 0 个真块被认出来（块内一直被当散文扫）。"""
        s = "<!-- auto:tool-index -->\n| `glb_probe.py` | cli |\n<!-- /auto -->\n"
        self.assertEqual(D.stale(s, {"glb_probe.py": "glb/glb_probe.py"}), [])
        self.assertEqual(D.rewrite(s, {"glb_probe.py": "glb/glb_probe.py"}), s)

    def test_legacy_named_closer_also_ignored(self):
        """历史块有人手写过 `/auto:name`：同样按块跳过（宽容读，不逼全仓改）。"""
        s = "<!-- auto:x -->\n<a>\n<!-- /auto:x -->\n"
        self.assertEqual(D.stale(s, {"a": "fam/a.py"}), [])

    def test_prose_still_checked(self):
        s = "见 `_rigcheck/glb_probe.py`\n<!-- auto:x -->\n<a>\n<!-- /auto -->\n"
        self.assertEqual(D.stale(s, {"glb_probe.py": "glb/glb_probe.py"}), ["glb_probe.py"])


class RunTest(unittest.TestCase):
    def test_check_does_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "docs"
            d.mkdir()
            p = d / "a.md"
            p.write_text("`_rigcheck/gone.py`", encoding="utf-8")
            changed, left = D.run(d, {"gone.py": "fam/gone.py"}, write=False)
            self.assertEqual((changed, left), (1, 1))
            self.assertEqual(p.read_text(encoding="utf-8"), "`_rigcheck/gone.py`")
            D.run(d, {"gone.py": "fam/gone.py"}, write=True)
            self.assertEqual(p.read_text(encoding="utf-8"), "`_rigcheck/fam/gone.py`")


if __name__ == "__main__":
    unittest.main()
