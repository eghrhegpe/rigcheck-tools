# -*- coding: utf-8 -*-
"""规则 24（silent-broad-except）负控：`except Exception: pass` 必须报（2026-12-13）。

失效方式与 def-drift 同类——判据写错就永远 0 命中。这里钉三件事：
1. 宽异常 + 仅 pass/continue → 必须报；
2. 窄异常 / 有实体动作 → 不许报（误报一次这条规则就会被关掉）；
3. 只有文档字符串 + pass 也算（docstring 不改变「静默」这件事）。
"""
import sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class SilentBroadExcept(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _w(self, name, src):
        (self.root / name).write_text(src, encoding="utf-8")
        return name

    def test_bare_except_pass_reports(self):
        self._w("a.py", "try:\n    g()\nexcept Exception:\n    pass\n")
        hits = T.check_silent_broad_except(self.root)
        self.assertEqual([h[0] for h in hits], ["a.py"], hits)

    def test_continue_counts_as_silent(self):
        self._w("b.py", "for i in range(3):\n    try:\n        g(i)\n    except BaseException:\n        continue\n")
        self.assertIn("b.py", [h[0] for h in T.check_silent_broad_except(self.root)])

    def test_docstring_plus_pass_still_silent(self):
        self._w("c.py", 'try:\n    g()\nexcept Exception:\n    """ignore"""\n    pass\n')
        self.assertIn("c.py", [h[0] for h in T.check_silent_broad_except(self.root)])

    def test_narrow_except_is_clean(self):
        self._w("d.py", "try:\n    g()\nexcept ValueError:\n    pass\n")
        self.assertEqual(T.check_silent_broad_except(self.root), [])

    def test_body_with_real_action_is_clean(self):
        self._w("e.py", "try:\n    g()\nexcept Exception as e:\n    print('skip', e)\n")
        self.assertEqual(T.check_silent_broad_except(self.root), [])


if __name__ == "__main__":
    unittest.main()
