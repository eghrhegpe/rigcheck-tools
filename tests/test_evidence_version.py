# -*- coding: utf-8 -*-
import unittest
from core import evidence_version as ev


class TestEvidenceVersion(unittest.TestCase):
    def test_sha256_rules(self):
        good = "a" * 64
        self.assertEqual(ev.sha256_problem(good), "")
        self.assertEqual(ev.sha256_problem("a" * 63), "bad_length")
        self.assertEqual(ev.sha256_problem("z" * 64), "non_hex")
        self.assertEqual(ev.sha256_problem("A" * 64), "uppercase_not_allowed")
        self.assertEqual(ev.sha256_problem(None), "missing")
        self.assertEqual(ev.sha256_problem(""), "missing")
        self.assertTrue(ev.is_valid_sha256(good))
        self.assertFalse(ev.is_valid_sha256("Z" * 64))

    def test_version_kind_and_issue(self):
        base = {"source_file": "scan.blend", "source_sha256": "a" * 64}
        self.assertEqual(ev.version_kind(base), "blend")
        self.assertEqual(ev.version_issue(base), "")
        self.assertEqual(ev.version_issue({**base, "source_kind": "glb"}), "")
        self.assertEqual(ev.version_kind({**base, "source_kind": "glb"}), "glb")
        self.assertEqual(ev.version_issue({**base, "source_file": "scan.glb"}), "")
        self.assertEqual(ev.version_issue({"source_file": "scan.obj", "source_sha256": "a" * 64}),
                         "source_kind_unknown")
        self.assertEqual(ev.version_issue({"source_sha256": "a" * 64}), "source_file_missing")
        self.assertEqual(ev.version_issue({**base, "source_sha256": "A" * 64}),
                         "uppercase_not_allowed")
        self.assertEqual(ev.version_issue(None), "missing")


if __name__ == "__main__":
    unittest.main()
