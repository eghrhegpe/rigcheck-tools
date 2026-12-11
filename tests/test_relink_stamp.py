# -*- coding: utf-8 -*-
"""test_relink_stamp.py — 「落盘」之后「认账」：用盘上现有 GLB 重写 sha

`relink --write --inplace` 会造出**新字节**的 GLB，账里的旧 sha 必然全错。
`--stamp` 负责以盘为准重写，但必须留证据（`sha_src=relink` + 时间戳），
不能被当成「从来没变过」；而且反复跑要幂等。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


def _mk(root: Path, payload: bytes, sha="old", mb=0.0):
    a = root / "rigcheck-dist" / "某资产"
    (a / "私服" / "绑定工作区（tripo-p2.0）").mkdir(parents=True, exist_ok=True)
    g = a / "私服" / "绑定工作区（tripo-p2.0）" / "x.glb"
    g.write_bytes(payload)
    doc = {"files": {"blend": "某资产/私服/绑定工作区（tripo-p2.0）/x.blend",
                     "glb": "某资产/私服/绑定工作区（tripo-p2.0）/x.glb",
                     "glb_sha": sha, "glb_mb": mb}}
    (a / "asset.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return a / "asset.json"


class Stamp(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.root = Path(self.t.name)
        self._old = runmod.ROOT
        runmod.ROOT = self.root
        self.args = types.SimpleNamespace(stamp=True)

    def tearDown(self):
        runmod.ROOT = self._old
        self.t.cleanup()

    def test_stamp_rewrites_sha_and_marks_source(self):
        payload = b"glb-bytes-v1"
        aj = _mk(self.root, payload, sha="old")
        runmod.cmd_relink_stamp(self.args)
        doc = json.loads(aj.read_text(encoding="utf-8"))
        fs = doc["files"]
        self.assertEqual(fs["glb_sha"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(fs["sha_src"], "relink")
        self.assertIn("sha_stamped", fs)
        self.assertTrue(aj.with_suffix(".json.bak").exists())

    def test_stamp_is_idempotent(self):
        aj = _mk(self.root, b"abc", sha="old")
        runmod.cmd_relink_stamp(self.args)
        first = aj.read_text(encoding="utf-8")
        bak = aj.with_suffix(".json.bak")
        if bak.exists():
            bak.unlink()
        runmod.cmd_relink_stamp(self.args)
        self.assertEqual(first, aj.read_text(encoding="utf-8"))  # 内容不变
        self.assertFalse(bak.exists())                            # 一致时不备份

    def test_stamp_skips_missing_glb(self):
        aj = _mk(self.root, b"abc", sha="old")
        (aj.parent / "私服" / "绑定工作区（tripo-p2.0）" / "x.glb").unlink()
        runmod.cmd_relink_stamp(self.args)
        self.assertEqual(json.loads(aj.read_text(encoding="utf-8"))["files"]["glb_sha"], "old")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
