# -*- coding: utf-8 -*-
"""test_diagnostics/probes/bootstrap_assets.py — 无 asset.json 资产补档的回归（2026-12-03）。

钉住四条：
1. 阶段只从 `说明.md` 的「当前阶段」抄，抄不到就不补；
2. views 按盘上文件名建，合集/怪名不进 views；
3. 权威源立绘只有 1 张才登记 character_art，多张＝「还没选」，绝不替人选；
4. `files.blend/glb` 不许凭空出现（S1 没有交付件）。

跑法：python test_diagnostics/probes/bootstrap_assets.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import bootstrap_assets as b  # noqa: E402


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def asset(self, note: str | None = "**当前阶段：S1（生成件已产出）。**",
              arts: tuple = ("立绘.png",), views: tuple = ("front.png", "left.png")) -> Path:
        ad = self.root / "樱花云-所长"
        (ad / "常服" / "参考图" / "权威源立绘").mkdir(parents=True)
        (ad / "常服" / "参考图" / "三视图输入源").mkdir(parents=True)
        for a in arts:
            (ad / "常服" / "参考图" / "权威源立绘" / a).write_text("x", encoding="utf-8")
        for v in views:
            (ad / "常服" / "参考图" / "三视图输入源" / v).write_text("x", encoding="utf-8")
        if note is not None:
            (ad / "说明.md").write_text(note, encoding="utf-8")
        return ad


class TestStage(_Base):
    def test_reads_stage(self):
        self.assertEqual(b.stage_of(self.asset().joinpath("说明.md")), "S1")

    def test_missing_stage_means_no_doc(self):
        ad = self.asset(note="# 所长\n\n没什么阶段。\n")
        self.assertIsNone(b.build(ad))

    def test_existing_asset_json_untouched(self):
        ad = self.asset()
        (ad / "asset.json").write_text("{}", encoding="utf-8")
        self.assertIsNone(b.build(ad))


class TestRefs(_Base):
    def test_single_art_registered(self):
        d = b.build(self.asset(views=("front.png", "back.png", "怪名.png")))
        outfit = d["refs"]["outfits"]["常服"]
        self.assertEqual(outfit["character_art"], "常服/参考图/权威源立绘/立绘.png")
        self.assertEqual(sorted(outfit["views"]), ["back", "front"])

    def test_multi_art_not_registered(self):
        d = b.build(self.asset(arts=("a.png", "b.png")))
        self.assertNotIn("character_art", d["refs"]["outfits"]["常服"])

    def test_no_deliver_pointer(self):
        d = b.build(self.asset())
        self.assertNotIn("blend", d["files"])
        self.assertNotIn("glb", d["files"])
        self.assertEqual(d["files"]["stage"], "S1")

    def test_material_flag_from_legacy_json(self):
        ad = self.asset()
        (ad / "素材.json").write_text(
            json.dumps({"material": True, "reason": "仅作对照"}, ensure_ascii=False),
            encoding="utf-8")
        d = b.build(ad)
        self.assertTrue(d["material"])
        self.assertEqual(d["material_reason"], "仅作对照")


class TestRun(_Base):
    def test_write_moves_legacy_material(self):
        ad = self.asset()
        (ad / "素材.json").write_text(json.dumps({"material": True}), encoding="utf-8")
        b.run(self.root, write=True)
        self.assertTrue((ad / "asset.json").is_file())
        self.assertTrue((ad / "素材.json.bak-boot").is_file())
        self.assertFalse((ad / "素材.json").exists())

    def test_dry_run_writes_nothing(self):
        ad = self.asset()
        b.run(self.root, write=False)
        self.assertFalse((ad / "asset.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
