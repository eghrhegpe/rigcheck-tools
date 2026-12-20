# -*- coding: utf-8 -*-
"""toollint 入口根解析：走 paths_hash 单源，并支持显式 RIGCHECK_MAIN_ROOT。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import toollint  # noqa: E402
import paths_hash  # noqa: E402


class EntryRootsTest(unittest.TestCase):
    def test_uses_get_roots_main_and_tool(self):
        with tempfile.TemporaryDirectory() as td:
            tool = Path(td) / "tool"
            tool.mkdir()
            main = Path(td) / "main"
            main.mkdir()
            roots = paths_hash.Roots(tool_root=tool, main_root=main, reports_root=tool / "reports")
            with mock.patch.object(paths_hash, "TOOL_REPO_ROOT", tool), \
                 mock.patch.object(paths_hash, "get_roots", return_value=roots) as gr:
                got = toollint.entry_roots(tool)
            self.assertEqual(got, (main, tool))
            gr.assert_called_once_with()

    def test_env_main_root_override_applies_to_script_root(self):
        with tempfile.TemporaryDirectory() as td:
            tool = Path(td) / "tool"
            tool.mkdir()
            (tool / "paths_hash.py").write_text("", encoding="utf-8")
            (tool / "architecture.json").write_text("", encoding="utf-8")
            main = Path(td) / "main"
            main.mkdir()
            with mock.patch.object(paths_hash, "TOOL_REPO_ROOT", tool), \
                 mock.patch.dict(os.environ, {"RIGCHECK_MAIN_ROOT": str(main)}, clear=False):
                got = toollint.entry_roots(tool)
            self.assertEqual(got[0], main)


if __name__ == "__main__":
    unittest.main(verbosity=2)
