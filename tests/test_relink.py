# -*- coding: utf-8 -*-
"""test_relink.py — 账 vs 盘：glb 缺了，能不能从 .blend 重导

docs/806 的后续：14 个资产里 12 个的账指向的 GLB 不在盘上。但 `.blend` 大多在，
所以「缺 GLB」不等于「不能复核」。relink 只回答两件事：
① 这处缺失有没有源（.blend 在不在）；② 给了 --write 才动，且不自动改账。
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


class Relink(unittest.TestCase):
    def _tree(self, tmp, has_blend=True, has_glb=False):
        dist = Path(tmp) / "rigcheck-dist" / "A"
        dist.mkdir(parents=True)
        if has_blend:
            (dist / "a.blend").write_bytes(b"x")
        if has_glb:
            (dist / "a.glb").write_bytes(b"x")
        (dist / "asset.json").write_text(json.dumps({
            "files": {"blend": "A/a.blend", "glb": "A/a.glb"}}), encoding="utf-8")
        return Path(tmp)

    def test_consistent_is_rc0_and_says_so(self):
        with tempfile.TemporaryDirectory() as t:
            root = self._tree(t, has_blend=True, has_glb=True)
            buf = io.StringIO()
            with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
                rc = runmod.cmd_relink(mock.Mock(write=False, strict=True))
            self.assertEqual(rc, 0)
            self.assertIn("一致", buf.getvalue())

    def test_missing_glb_with_blend_is_reshipable(self):
        with tempfile.TemporaryDirectory() as t:
            root = self._tree(t, has_blend=True, has_glb=False)
            buf = io.StringIO()
            with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
                rc = runmod.cmd_relink(mock.Mock(write=False, strict=False))
            out = buf.getvalue()
            self.assertEqual(rc, 0)          # 只读恒 0
            self.assertIn("可重导", out)
            self.assertIn("共 1 处", out)

    def test_missing_blend_is_strict_rc1(self):
        with tempfile.TemporaryDirectory() as t:
            root = self._tree(t, has_blend=False, has_glb=False)
            buf = io.StringIO()
            with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
                rc = runmod.cmd_relink(mock.Mock(write=False, strict=True))
            self.assertEqual(rc, 1)
            self.assertIn("无源", buf.getvalue())


class RelinkBuckets(unittest.TestCase):
    """台账类与已丢失件不该被算成「无源缺件」（12-06：混元素材 / 独角兽）。"""

    def _tree(self, tmp, doc):
        dist = Path(tmp) / "rigcheck-dist" / "A"
        dist.mkdir(parents=True)
        (dist / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return Path(tmp)

    def test_material_ledger_not_counted_as_missing(self):
        root = self._tree(tempfile.mkdtemp(), {
            "bind": "-",
            "files": {"glb": "A/生成源（混元3d-3.0）/a.glb"}})
        buf = io.StringIO()
        with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
            rc = runmod.cmd_relink(mock.Mock(write=False, strict=True))
        out = buf.getvalue()
        self.assertEqual(rc, 0)                 # 素材台账不是缺陷，strict 也不红
        self.assertIn("素材台账", out)
        self.assertIn("无源 0", out)

    def test_lost_with_source_is_redoable(self):
        """成品丢但生成源在 → 必须说「源在（可重做）」，不能含糊成「没素材」。"""
        with tempfile.TemporaryDirectory() as t:
            root = self._tree(t, {
                "bind": "ok",
                "files": {"blend": "A/a.blend", "glb": "A/a.glb", "deliverable_lost": "2026-12-04"}})
            src = root / "rigcheck-assets" / "A" / "常服" / "生成源（tripo3d-p2）" / "贴图生成（4Kpbr）"
            src.mkdir(parents=True)
            (src / "a-v1.obj").write_bytes(b"v 0 0 0\n" * 100)
            buf = io.StringIO()
            with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
                runmod.cmd_relink(mock.Mock(write=False, strict=False))
            self.assertIn("源在（可重做", buf.getvalue())

    def test_deliverable_lost_is_a_known_state(self):
        root = self._tree(tempfile.mkdtemp(), {
            "bind": "ok",
            "files": {"blend": "A/a.blend", "glb": "A/a.glb", "deliverable_lost": "2026-12-04"}})
        buf = io.StringIO()
        with mock.patch.object(runmod, "ROOT", root), redirect_stdout(buf):
            rc = runmod.cmd_relink(mock.Mock(write=False, strict=True))
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("成品丢·源也无", out)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
