"""ledger_paths 的测试：登记路径必须落在提交树里，改也只改自己那一条。"""
import unittest

from tools.asset import ledger_paths as L


class StaleTest(unittest.TestCase):
    def test_detects_missing_file(self):
        tools = {"a": {"file": "gone.py"}, "b": {"file": "fam/x.py"}}
        paths = {"fam/x.py": True}
        self.assertEqual(L.stale(tools, paths), [("a", "gone.py")])

    def test_suggestion_uses_unique_basename(self):
        moved = L.moved_index({"glb/glb_probe.py": True, "anim/a.py": True})
        self.assertEqual(L.suggestion("glb_probe.py", {}, moved), "glb/glb_probe.py")

    def test_ambiguous_basename_is_not_suggested(self):
        moved = L.moved_index({"a/x.py": True, "b/x.py": True})
        self.assertIsNone(L.suggestion("x.py", {}, moved))


class OnDiskTest(unittest.TestCase):
    """「在盘不在树」不算错：搬家未提交时整棵树都在漂。"""

    def test_uncommitted_move_is_ok(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            (r / "fam").mkdir()
            (r / "fam" / "a.py").write_text("x=1\n", encoding="utf-8")
            self.assertEqual(L.stale({"a": {"file": "fam/a.py"}}, {}, r), [])

    def test_missing_everywhere_is_red(self):
        self.assertEqual(L.stale({"a": {"file": "nope.py"}}, {}, "/tmp"), [("a", "nope.py")])


class PatchTest(unittest.TestCase):
    def test_patches_dict_style(self):
        s = '"glb_probe": {"file": "glb_probe.py", "runner": "py"},\n'
        out = L.patch_text(s, "glb_probe", "glb_probe.py", "glb/glb_probe.py")
        self.assertIn('"file": "glb/glb_probe.py"', out)
        self.assertNotIn('"file": "glb_probe.py"', out)

    def test_patches_assignment_style(self):
        s = '    T["glb_probe"] = {"file": "glb_probe.py", "runner": "py"}\n'
        out = L.patch_text(s, "glb_probe", "glb_probe.py", "glb/glb_probe.py")
        self.assertIn('"file": "glb/glb_probe.py"', out)

    def test_does_not_touch_other_entries(self):
        s = ('"glb_probe": {"file": "glb_probe.py"},\n'
             '"other": {"file": "glb_probe.py"},\n')
        out = L.patch_text(s, "glb_probe", "glb_probe.py", "glb/glb_probe.py")
        self.assertEqual(out.count('"file": "glb_probe.py"'), 1)
        self.assertEqual(out.count('"file": "glb/glb_probe.py"'), 1)


if __name__ == "__main__":
    unittest.main()
