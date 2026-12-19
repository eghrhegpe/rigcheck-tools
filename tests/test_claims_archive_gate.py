# -*- coding: utf-8 -*-
"""claim_gate 的归档搬家触发（2026-12-17 补）。

背景：docs 904–912 搬进 docs/_archive/ 后 claims.jsonl 没动，staged-only 的 claims 闸不触发，
12 条结论证据路径悄悄失效。补的判据：本次 staged 新进 docs/_archive/ 的文档若被某条
ACTIVE 结论按旧路径 docs/<名> 引用 → claim_gate 直接拦并给出改指清单。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.ci import precommit_paths as P  # noqa: E402


class ArchiveMoveGate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs" / "claims").mkdir(parents=True)
        (self.tmp / "docs" / "_archive").mkdir(parents=True)
        rows = [
            {"id": "C-1", "status": "ACTIVE", "evidence": ["docs/904-old.md"]},
            {"id": "C-2", "status": "WITHDRAWN", "evidence": ["docs/905-old.md"]},
            {"id": "C-3", "status": "ACTIVE", "evidence": ["docs/live.md"]},
        ]
        (self.tmp / "docs" / "claims" / "claims.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        (self.tmp / "docs" / "live.md").write_text("x\n", encoding="utf-8")
        self._old = os.environ.pop("CLAIMS_GATE", None)

    def tearDown(self):
        if self._old is not None:
            os.environ["CLAIMS_GATE"] = self._old

    def test_new_archive_move_hits_active_claim(self):
        refs = P._claims_archived_refs(str(self.tmp), ["docs/_archive/904-old.md"])
        self.assertEqual(refs, [("C-1", "docs/904-old.md", "docs/_archive/904-old.md")])
        blocked, msg = P.claim_gate(str(self.tmp), ["docs/_archive/904-old.md"])
        self.assertTrue(blocked)
        self.assertIn("C-1", msg)
        self.assertIn("docs/_archive/904-old.md", msg)

    def test_withdrawn_claim_not_blocking(self):
        refs = P._claims_archived_refs(str(self.tmp), ["docs/_archive/905-old.md"])
        self.assertEqual(refs, [])

    def test_unrelated_staged_not_blocking(self):
        blocked, _ = P.claim_gate(str(self.tmp), ["docs/live.md"])
        self.assertFalse(blocked)


if __name__ == "__main__":
    unittest.main()
