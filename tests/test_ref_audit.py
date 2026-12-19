# -*- coding: utf-8 -*-
"""test_ref_audit.py — 参考图分区体检的回归（2026-12-03）。

钉住的是「AI 该喂哪张图」这件事本身，不是目录名好不好看：
1. 权威源只能 1 张（多 = 没做选择）；
2. 输入源里不许出现合集图（Tripo 要拆单张、最多 4 张）；
3. 生成输入位不许指向 整件三视图/分件图/补充参考/选稿池；
4. 旧名（原始立绘 / views）能容忍读取，但必须报「待改名」；
5. 资产级 参考图 平铺一堆候选要报出来（碧蓝实测 13 张全平铺）。

跑法：python test_ref_audit.py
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

from tools.asset import ref_audit as ra  # noqa: E402

OUTFIT = "和服"


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.asset = self.root / "千恋万花-丛雨"
        self.out = self.asset / OUTFIT
        (self.out / "参考图").mkdir(parents=True)

    def tearDown(self):
        self._td.cleanup()

    def png(self, rel, name="a.png"):
        p = self.out / "参考图" / rel / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p

    def refs(self, outfit_refs):
        (self.asset / "asset.json").write_text(
            json.dumps({"refs": {"outfits": {OUTFIT: outfit_refs}}}, ensure_ascii=False),
            encoding="utf-8")

    def audit(self):
        return ra.audit_asset(self.asset)

    def codes(self):
        return sorted({(f["code"], f["level"]) for f in self.audit()})


class T1_合规(_Base):
    def test_clean_outfit_has_no_findings(self):
        self.png(ra.ART, "立绘.png")
        for v in ("front", "left", "back", "right"):
            self.png(ra.VIEW, f"{v}.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/立绘.png",
                   "views": {v: f"{OUTFIT}/参考图/{ra.VIEW}/{v}.png"
                             for v in ("front", "left", "back", "right")}})
        self.assertEqual(self.audit(), [])


class T2_权威源唯一(_Base):
    def test_two_art_files_with_pointer_is_soft(self):
        """同服装多张是允许的（正面出图差时用侧身），只要有指针指明挑的是哪张。"""
        self.png(ra.ART, "a.png")
        self.png(ra.ART, "b-侧身.png")
        self.png(ra.VIEW, "front.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        found = self.audit()
        self.assertEqual([f for f in found if f["level"] == "hard"], [])
        self.assertTrue(any("备用视角" in f["msg"] for f in found), found)

    def test_two_art_files_without_pointer_is_hard(self):
        """没有指针时，脚本无法知道 AI 挑的是哪张，这才是要报的。"""
        self.png(ra.ART, "a.png")
        self.png(ra.ART, "b.png")
        self.png(ra.VIEW, "front.png")
        self.refs({"views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        hard = [f for f in self.audit() if f["level"] == "hard"]
        self.assertEqual(len(hard), 1)
        self.assertEqual(hard[0]["code"], "N1")

    def test_legacy_names_are_tolerated_but_flagged(self):
        """旧名要多报一条「待改名」的软提醒，而不是当缺失报硬错。"""
        self.png(ra.ART_OLD, "a.png")
        self.png(ra.VIEW_OLD, "front.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART_OLD}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW_OLD}/front.png"}})
        found = self.audit()
        self.assertEqual([f for f in found if f["level"] == "hard"], [])
        self.assertEqual(sum(1 for f in found if f["code"] == "N4"), 2)


class T2b_资产级指针(_Base):
    def test_outfit_without_own_pointer_falls_back_to_asset_level(self):
        """主服装的 character_art 只写在资产级时，别把服装层多张判成「无从复核」。"""
        self.png(ra.ART, "a.png")
        self.png(ra.ART, "b-侧身.png")
        self.png(ra.VIEW, "front.png")
        (self.asset / "asset.json").write_text(json.dumps({"refs": {
            "character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
            "outfits": {OUTFIT: {"views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}}}}},
            ensure_ascii=False), encoding="utf-8")
        self.assertEqual([f for f in self.audit() if f["level"] == "hard"], [])


class T3_输入源(_Base):
    def test_sheet_in_input_dir_is_hard(self):
        self.png(ra.ART, "a.png")
        self.png(ra.VIEW, "丛雨-三视图.png")
        self.png(ra.VIEW, "front.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        hard = [f for f in self.audit() if f["level"] == "hard"]
        self.assertTrue(any("合集" in f["msg"] for f in hard), hard)

    def test_unregistered_view_group_is_soft(self):
        self.png(ra.ART, "a.png")
        self.png(ra.VIEW, "front.png")
        self.png(f"{ra.VIEW}2", "x.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        soft = [f for f in self.audit() if f["code"] == "N2" and f["level"] == "soft"]
        self.assertTrue(any("未登记" in f["msg"] for f in soft), soft)


class T4_输入位(_Base):
    def test_input_pointer_to_sheet_dir_is_hard(self):
        self.png(ra.ART, "a.png")
        self.png(ra.VIEW, "front.png")
        self.png(ra.SHEET, "合集.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
                   "views": {"sheet": f"{OUTFIT}/参考图/{ra.SHEET}/合集.png",
                             "front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        hard = [f for f in self.audit() if f["code"] == "N3"]
        self.assertEqual(len(hard), 1)


class T5_资产级(_Base):
    def test_flat_asset_level_candidates_are_hard(self):
        """碧蓝实测：13 张官方立绘平铺在 资产/参考图/原始立绘/。"""
        for i in range(13):
            p = self.asset / "参考图" / ra.ART_OLD / f"换装{i}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        self.png(ra.ART, "a.png")
        self.png(ra.VIEW, "front.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW}/front.png"}})
        msgs = [f["msg"] for f in self.audit() if f["level"] == "hard"]
        self.assertTrue(any("13 张" in m for m in msgs), msgs)


class T6_改名清单(_Base):
    def test_plan_counts_dirs_and_pointers(self):
        self.png(ra.ART_OLD, "a.png")
        self.png(ra.VIEW_OLD, "front.png")
        self.refs({"character_art": f"{OUTFIT}/参考图/{ra.ART_OLD}/a.png",
                   "views": {"front": f"{OUTFIT}/参考图/{ra.VIEW_OLD}/front.png"}})
        plan = ra.rename_plan(self.asset)
        self.assertEqual(len(plan), 2)
        self.assertEqual({p["from"] for p in plan},
                         {f"{ra.slots.REF}/{ra.ART_OLD}/", f"{ra.slots.REF}/{ra.VIEW_OLD}/"})
        self.assertEqual(sum(p["refs_ptrs"] for p in plan), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
