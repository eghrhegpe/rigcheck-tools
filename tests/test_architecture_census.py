# -*- coding: utf-8 -*-
"""architecture_census 测绘/体检/治理回归：临时假仓 + 活仓基线。"""
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.inventory import architecture_census as ac  # noqa: E402


def _write(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _fixture(root: Path):
    _write(root, "architecture.json", json.dumps({
        "schema": 1,
        "layers": {"tools": {"scripts": True, "subdirs": ["gate", "uv"]}},
    }))
    _write(root, "tools/__init__.py", "")
    _write(root, "tools/gate/__init__.py", "")
    _write(root, "tools/gate/gate_check.py",
           "import argparse\nif __name__ == '__main__':\n    argparse.ArgumentParser()\n")
    _write(root, "tools/gate/README.md", "# gate\n")
    _write(root, "tools/gate/gate_extra.py", "X = 1\n")
    _write(root, "tools/uv/__init__.py", "")
    _write(root, "tools/uv/uv_util.py", "def go():\n    return 1\n")
    _write(root, "tools/loose.py", "X = 2\n")
    _write(root, "anim/anim_x.py", "X = 1\n")
    _write(root, "probes/probe_x.py", "X = 1\n")
    _write(root, "root_tool.py", "X = 1\n")
    _write(root, "toollint.py", "RULES = ['gate_check']\n")
    _write(root, "tests/test_gate_check.py", "def test_x():\n    assert True\n")
    _write(root, "tests/test_anim_x.py", "import anim_x\ndef test_x():\n    assert anim_x\n")
    _write(root, "flows/flow_x.py", "X = 1\n")
    _write(root, "tests/test_flow_path.py",
           "from pathlib import Path\nP = Path('flow_x.py')\n")


class ArchitectureCensusTest(unittest.TestCase):
    def test_map_audit_and_ratchet(self):
        from registry import invalidate
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _fixture(root)
            invalidate()
            mp = ac.build_map(root)
            groups = mp["groups"]
            self.assertIn("tools/gate", groups)
            self.assertIn("tools/uv", groups)
            self.assertIn("anim", groups)
            self.assertIn("probes", groups)
            self.assertIn("(root)", groups)
            self.assertTrue(groups["flows"]["rule_layer"]["tests"])
            gate = groups["tools/gate"]
            self.assertTrue(gate["rule_layer"]["exists"])
            self.assertTrue(any(t.endswith("test_gate_check.py")
                                for t in gate["rule_layer"]["tests"]))
            self.assertTrue(any(g["path"].endswith("gate_check.py")
                                and "toollint.py" in g["wired_to"]
                                for g in gate["rule_layer"]["gates"]))
            self.assertTrue(groups["tools/uv"]["rule_layer"]["exists"] is False)
            self.assertEqual(groups["probes"]["canonical_count"], 0)

            aud = ac.audit_map(mp)
            self.assertIn("tools/uv", aud["findings"]["missing_rule_layer"])
            self.assertIn("probes", aud["findings"]["noncanonical_groups"])
            self.assertIn("tools", aud["findings"]["layer_root_files"])

            base = root / "baseline.json"
            ac.write_baseline(base, aud)
            self.assertTrue(ac.check_audit(aud, ac._load_baseline(base))["ok"])

            # 新增一个无规则层且非规范的组 → 必须产生新债
            _write(root, "newfam/new_x.py", "X = 1\n")
            invalidate()
            aud2 = ac.audit_map(ac.build_map(root))
            res = ac.check_audit(aud2, ac._load_baseline(base))
            self.assertFalse(res["ok"])
            self.assertTrue(any(v["kind"] == "missing_rule_layer" and v["item"] == "newfam"
                                for v in res["violations"]))

    def test_root_group_recognizes_explicit_root_standard(self):
        from registry import invalidate
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _fixture(root)
            _write(root, "ROOT_STANDARD.md", "# root standard\n")
            _write(root, "OTHER.md", "# not a root standard\n")
            invalidate()
            mp = ac.build_map(root)
            self.assertEqual(mp["groups"]["(root)"]["rule_layer"]["standards"],
                             ["ROOT_STANDARD.md"])

    def test_declared_library_and_auxiliary_groups_are_not_noncanonical_debt(self):
        from registry import invalidate
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _fixture(root)
            _write(root, "architecture.json", json.dumps({
                "schema": 1,
                "layers": {"tools": {"scripts": True, "subdirs": ["gate", "uv"]}},
                "libraries": {"sharedlib": {"purpose": "共享库测试"}},
                "auxiliary": {"scratch": {"purpose": "辅助目录测试"}},
            }))
            _write(root, "sharedlib/__init__.py", "")
            _write(root, "sharedlib/lib_x.py", "X = 1\n")
            _write(root, "scratch/one_off.py", "X = 1\n")
            invalidate()
            mp = ac.build_map(root)
            self.assertEqual(mp["groups"]["sharedlib"]["kind"], "library")
            self.assertEqual(mp["groups"]["scratch"]["kind"], "auxiliary")
            aud = ac.audit_map(mp)
            self.assertNotIn("sharedlib", aud["findings"]["noncanonical_groups"])
            self.assertNotIn("scratch", aud["findings"]["noncanonical_groups"])
            # 未声明的同形目录仍按新债处理
            _write(root, "undeclared_x.py", "X = 1\n")
            _write(root, "undeclared/one.py", "X = 1\n")
            invalidate()
            aud2 = ac.audit_map(ac.build_map(root))
            self.assertIn("undeclared", aud2["findings"]["noncanonical_groups"])

    def test_live_manifest_declares_purpose_for_library_and_auxiliary(self):
        manifest = json.loads((HERE / "architecture.json").read_text(encoding="utf-8"))
        for kind in ("libraries", "auxiliary"):
            declared = manifest.get(kind, {})
            self.assertTrue(declared, kind)
            for name, spec in declared.items():
                self.assertIsInstance(spec, dict, f"{kind}/{name}")
                self.assertTrue(str(spec.get("purpose", "")).strip(), f"{kind}/{name}")
                self.assertTrue((HERE / name).is_dir(), f"{kind}/{name}")

    @staticmethod
    def _same_name_map(*paths):
        return {"groups": {
            path: {"kind": "layer-subgroup" if "/" in path else "family",
                   "files_count": 1, "canonical_count": 1,
                   "rule_layer": {"exists": True, "gates": [], "standards": []}}
            for path in paths}}

    def test_existing_duplicate_group_watches_members_not_only_its_name(self):
        fixtures = (
            (("uv",), ("uv", "tools/uv"), ["tools/uv", "uv"], False),
            (("uv", "tools/uv"), ("uv", "tools/uv", "workflows/uv"), ["workflows/uv"], False),
            (("uv", "tools/uv"), ("uv", "workflows/uv"), ["workflows/uv"], True),
            (("uv", "tools/uv", "workflows/uv"), ("uv", "tools/uv"), [], True),
            (("uv", "tools/uv"), ("tools/uv", "uv"), [], False),
            (("uv", "tools/uv"), ("uv",), [], True),
        )
        for before, after, new, retired in fixtures:
            with self.subTest(before=before, after=after):
                old = ac.audit_map(self._same_name_map(*before))
                new_audit = ac.audit_map(self._same_name_map(*after))
                result = ac.check_audit(new_audit, old["findings"])
                self.assertEqual(result["ok"], not new)
                self.assertEqual(result["violations"], [
                    {"kind": "duplicate_group_names", "item": "uv", "groups": new}
                ] if new else [])
                self.assertEqual(result["stale"], [
                    {"kind": "duplicate_group_names", "item": "uv"}
                ] if retired else [])

    def test_check_command_names_the_new_member_without_rescanning(self):
        before = ac.audit_map(self._same_name_map("uv", "tools/uv"))
        after = self._same_name_map("uv", "tools/uv", "workflows/uv")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            baseline = root / "baseline.json"
            ac.write_baseline(baseline, before)
            out = io.StringIO()
            with patch.object(ac, "build_map", return_value=after) as scan, redirect_stdout(out):
                rc = ac.main(["check", "--root", str(root), "--baseline", str(baseline)])
            self.assertEqual(rc, 1, out.getvalue())
            self.assertIn("NEW duplicate_group_names: uv", out.getvalue())
            self.assertIn("workflows/uv", out.getvalue())
            scan.assert_called_once_with(root)

    def test_compound_group_names_keep_filename_only_test_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root, "architecture.json", json.dumps({
                "schema": 1,
                "layers": {"tools": {"scripts": True, "subdirs": ["sub_foo"]}},
            }))
            _write(root, "ren_film/render.py", "pass\n")
            _write(root, "tools/sub_foo/entry.py", "pass\n")
            for stem in (
                "ren_film_smoke", "ren__film_smoke", "ren_films_smoke",
                "tools_sub_foo_only", "toolssub_foo", "sub__foo_smoke",
            ):
                _write(root, f"tests/test_{stem}.py", "pass\n")
            report = ac.build_map(root)
            groups = report["groups"]
            self.assertEqual(groups["ren_film"]["rule_layer"]["tests"],
                             ["tests/test_ren_film_smoke.py"])
            self.assertEqual(groups["tools/sub_foo"]["rule_layer"]["tests"],
                             ["tests/test_tools_sub_foo_only.py"])
            missing = ac.audit_map(report)["findings"]["missing_rule_layer"]
            self.assertNotIn("ren_film", missing)
            self.assertNotIn("tools/sub_foo", missing)

    def test_filename_index_matches_legacy_underscore_boundaries(self):
        self.assertEqual(ac._group_test_name_tokens("Tools/Sub_Foo"),
                         {"tools/sub_foo", "tools_sub_foo", "sub_foo"})
        self.assertEqual(ac._group_test_name_tokens("(root)"), set())
        wanted = {"test", "ren_film", "ren__film", "film_smoke", "smoke",
                  "tools_sub_foo", "sub_foo", "_foo_", "片_段", "foo.bar"}
        stems = {
            "", "test", "TEST_REN_FILM_SMOKE", "test_ren__film_smoke",
            "test_ren_films_smoke", "test__foo__under", "test_片_段",
            "test_tools_sub_foo", "test_smoke\n", "test_foo.bar", "test_foo-bar",
        }
        for stem in stems:
            with self.subTest(stem=stem):
                expected = {t for t in wanted
                            if re.search(rf"(^|_){re.escape(t)}(_|$)", stem.lower())}
                self.assertEqual(set(ac._filename_test_tokens(stem, wanted)), expected)

    def test_rule_script_wired_by_registry_runtime_import_not_string_mention(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root, "architecture.json", json.dumps({
                "schema": 1,
                "layers": {"tools": {"scripts": True, "subdirs": ["gate", "uv"]}},
            }))
            _write(root, "tools/__init__.py", "")
            _write(root, "tools/gate/__init__.py", "")
            _write(root, "tools/uv/__init__.py", "")
            _write(root, "tools/gate/registry_audit.py", "X = 1\n")
            _write(root, "rigcheck_tools.py",
                   "TOOLS = {'registry_audit': {'file': 'registry_audit.py', 'runner': 'py'}}\n")
            _write(root, "tools/gate/runtime_audit.py", "X = 1\n")
            _write(root, "tools/uv/uv_consumer.py",
                   "from tools.gate import runtime_audit\n")
            _write(root, "tools/gate/mention_audit.py", "X = 1\n")
            _write(root, "tools/uv/uv_text_only.py",
                   "TEXT = 'mention_audit.py'  # 不是 import\n")
            mp = ac.build_map(root)
            gates = {g["path"]: g["wired_to"]
                     for g in mp["groups"]["tools/gate"]["rule_layer"]["gates"]}
            self.assertIn("rigcheck_tools.py", gates["tools/gate/registry_audit.py"])
            self.assertIn("tools/uv/uv_consumer.py", gates["tools/gate/runtime_audit.py"])
            self.assertEqual(gates["tools/gate/mention_audit.py"], [])
            self.assertEqual(ac.audit_map(mp)["findings"]["unwired_rule_scripts"],
                             ["tools/gate/mention_audit.py"])

    def test_live_baseline_is_green(self):
        mp = ac.build_map(HERE)
        aud = ac.audit_map(mp)
        res = ac.check_audit(aud, ac._load_baseline(ac.DEFAULT_BASELINE))
        self.assertTrue(res["ok"], res["violations"][:5])


if __name__ == "__main__":
    unittest.main()
