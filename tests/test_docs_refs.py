# -*- coding: utf-8 -*-
"""规则 21（docs-refs）负控：工具仓注释引用主仓不存在的 docs 编号（2026-12-13）。

跨仓引用漂移是常态（docs/130 实际是 138，靠人眼看才发现）。负控钉双向：
造的悬空号必须报；真实存在的号、test_*.py 里的合成夹具、子项节号（docs/142/E7）不许报。
"""
import sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import toollint as TL


class DocsRefs(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "142-uv.md").write_text("# x\n", encoding="utf-8")
        (self.root / "docs" / "decisions").mkdir()
        (self.root / "docs" / "decisions" / "ADR-005-options.md").write_text("# x\n", encoding="utf-8")
        self.here = self.root / "_rigcheck"
        self.here.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def _w(self, name, src):
        (self.here / name).write_text(src, encoding="utf-8")

    def test_dangling_number_reports(self):
        self._w("probe.py", "# 见 docs/999-nowhere\nx = 1\n")
        bad = TL.check_docs_refs(self.root, self.here)
        self.assertIn("999", [b[2] for b in bad], bad)

    def test_existing_number_is_clean(self):
        self._w("probe.py", "# 见 docs/142\nx = 1\n")
        self.assertEqual(TL.check_docs_refs(self.root, self.here), [])

    def test_test_file_fixtures_are_skipped(self):
        self._w("test_fixture.py", 'SRC = "# docs/999"  # 合成夹具\n')
        self.assertEqual(TL.check_docs_refs(self.root, self.here), [])

    def test_missing_main_repo_docs_is_unjudgeable_not_clean(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.assertIsNone(TL.check_docs_refs(empty, self.here))

    def test_adr_ref_checks_decisions_dir(self):
        self._w("probe.py", "# 见 docs/ADR-005\n")
        self.assertEqual(TL.check_docs_refs(self.root, self.here), [])
        self._w("probe.py", "# 见 docs/ADR-099\n")
        self.assertIn("ADR-099", [b[2] for b in TL.check_docs_refs(self.root, self.here)])


if __name__ == "__main__":
    unittest.main()
