# -*- coding: utf-8 -*-
"""门禁/报告的分类后扫描面：根级 glob 失明会导致审计假绿或报告归零。"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.probes import fuzz_census  # noqa: E402
from infrastructure.ci import cleanroom_audit, dir_hygiene  # noqa: E402
from infrastructure.inventory import script_inventory  # noqa: E402
from infrastructure.lint import dupe_audit, style_census  # noqa: E402
from tools.gate import check_path_literals  # noqa: E402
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


    def test_code_index_scans_family_scripts(self):
        from infrastructure.registry import code_index
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text(
                "def anim_go():\n    return 1\n", encoding="utf-8")
            mods = code_index.scan_modules(root)
            self.assertIn("anim_x", mods)
            self.assertEqual(mods["anim_x"]["path"].name, "anim_x.py")

    def test_dir_hygiene_orphans_scan_family_script(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
            r = dir_hygiene.orphans(root, refs=set(), blob="")
            names = {i["file"] for i in r["dead"] + r["mention_only"]}
            self.assertIn("anim/anim_x.py", names)

    def test_path_literals_scan_family_script(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "shot").mkdir()
            (root / "shot" / "shot_x.py").write_text(
                'X = "reports/shots/a.png"\n', encoding="utf-8")
            hits = check_path_literals.scan(root)
            self.assertEqual([h["file"] for h in hits], ["shot/shot_x.py"])

    def test_style_census_scans_family_script(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
            names = [p.name for p in style_census.files_of(root, recursive=False)]
            self.assertIn("anim_x.py", names)

    def test_cleanroom_bootstrap_checks_layered_bare_import(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "tests").mkdir()
            (root / "tools" / "geometry").mkdir(parents=True)
            (root / "tools" / "geometry" / "geo_x.py").write_text("Y = 1\n", encoding="utf-8")
            (root / "tests" / "test_a.py").write_text("import geo_x\n", encoding="utf-8")
            from unittest import mock
            with mock.patch.object(cleanroom_audit, "_py_files",
                                   return_value=[str(root / "tools" / "geometry" / "geo_x.py")]):
                hits = cleanroom_audit.scan_test_bootstrap(root)
            self.assertEqual([h["file"] for h in hits], ["tests/test_a.py"], hits)


    def test_loc_budget_delta_is_net_not_just_removed(self):
        base = {"a.py": {"kind": "prod", "loc": 10}, "gone.py": {"kind": "prod", "loc": 5}}
        now = {"a.py": {"kind": "prod", "loc": 12}, "new.py": {"kind": "prod", "loc": 20}}
        d = loc_budget.summarize_delta(base, now, 15)
        self.assertEqual(d["delta"], 17)       # 32 - 15，不是只算删掉的 5/改写 -2
        self.assertEqual(d["changed_delta"], 2)
        self.assertEqual(d["new_loc"], 20)
        self.assertEqual(d["removed"], 5)

    def test_fuzz_census_candidates_include_family_script(self):
        import os
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "anim").mkdir()
            (root / "anim" / "anim_x.py").write_text(
                "import argparse\nparser = argparse.ArgumentParser()\n", encoding="utf-8")
            from unittest import mock
            with mock.patch.object(fuzz_census, "HERE", root):
                names = [p.name for p in fuzz_census.candidates()]
            self.assertIn("anim_x.py", names)


if __name__ == "__main__":
    unittest.main()
