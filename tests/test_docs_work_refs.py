# -*- coding: utf-8 -*-
"""规则 22（docs-work-refs）负控：docs 引用已清仓的 `.work` 脚本（2026-12-13）。

销账口径（R7-F22）：自陈退役即算结清——文档头部「退役：…已随工作区清仓」管全文，
引用行内写同样一句话管这一条。负控必须同时钉住「死路径要报」和「自陈后不许报」。
"""
import sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import toollint as TL


class DocsWorkRefs(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "docs").mkdir()
        (self.root / "莲" / ".work").mkdir(parents=True)
        (self.root / "莲" / ".work" / "alive.py").write_text("x=1\n", encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def _doc(self, name, text):
        (self.root / "docs" / name).write_text(text, encoding="utf-8")

    def test_dead_work_ref_is_stale(self):
        self._doc("a.md", "跑 `莲/.work/gone.py` 得读数。\n")
        retired, stale = TL.check_docs_work_refs(self.root)
        # 读数只到 `.work/x.py`，不带资产前缀（跨资产同名脚本会合并成一条；已知边界，暂不改口径）
        self.assertEqual(stale, [".work/gone.py"], (retired, stale))

    def test_existing_work_script_is_clean(self):
        self._doc("a.md", "跑 `莲/.work/alive.py`。\n")
        retired, stale = TL.check_docs_work_refs(self.root)
        self.assertEqual(stale, [])

    def test_inline_declaration_clears_it(self):
        self._doc("a.md", "跑 `莲/.work/gone.py`（已随工作区清仓）。\n")
        retired, stale = TL.check_docs_work_refs(self.root)
        self.assertEqual(stale, [])
        self.assertEqual(retired, 1)

    def test_head_declaration_covers_whole_doc(self):
        self._doc("b.md", "> 退役：相关脚本已随工作区清仓\n\n下略。跑 `莲/.work/gone.py`。\n")
        retired, stale = TL.check_docs_work_refs(self.root)
        self.assertEqual(stale, [])

    def test_no_docs_dir_is_clean(self):
        empty = self.root / "nodocs"
        empty.mkdir()
        self.assertEqual(TL.check_docs_work_refs(empty), (0, []))


if __name__ == "__main__":
    unittest.main()
