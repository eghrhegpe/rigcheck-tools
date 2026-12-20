# -*- coding: utf-8 -*-
"""门禁/报告的分类后扫描面：根级 glob 失明会导致审计假绿或报告归零。"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.inventory import script_inventory  # noqa: E402
from infrastructure.lint import dupe_audit  # noqa: E402
from tools.gate import hits_audit, skill_cmd_check  # noqa: E402
from tools.viewer import loc_budget  # noqa: E402


class GateScanScope(unittest.TestCase):
    def test_hits_audit_scans_family_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "shot").mkdir()
            (root / "shot" / "shot_x.py").write_text(
                "def go(src):\n    record_hit(src)\n", encoding="utf-8")
            fails = hits_audit.audit(root, ledger=root / "none.jsonl")[0]
            self.assertTrue(any(f.startswith("A2 ") for f in fails), fails)

    def test_skill_cmd_check_sees_family_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text("", encoding="utf-8")
            self.assertIn("anim_x.py", skill_cmd_check.script_names(root))

    def test_loc_budget_scans_family_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "shot").mkdir()
            (root / "shot" / "shot_x.py").write_text("# 1\n# 2\n", encoding="utf-8")
            got = loc_budget.scan(root=root)
            self.assertIn("shot_x.py", got)
            self.assertEqual(got["shot_x.py"]["loc"], 2)


    def test_dupe_audit_scans_family_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
            self.assertIn("anim_x.py", [p.name for p in dupe_audit._source_files(root)])

    def test_script_inventory_scans_family_scripts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
            self.assertIn("anim_x.py", [p.name for p in script_inventory._source_files(root)])


if __name__ == "__main__":
    unittest.main()
