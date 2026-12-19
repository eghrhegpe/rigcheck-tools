# -*- coding: utf-8 -*-
"""test_rename_ref_slots.py — 参考图分区改名器的回归（2026-12-03）。

三条语义：
1. 只改目录名，不动单张图（AI 挑哪张靠 refs，靠删图“唯一化”是错的）；
2. refs 里的指针跟着改，改完仍指得到文件；
3. 每个改过的目录记一条目录级账（历史文档靠它不悬空）。

跑法：python test_rename_ref_slots.py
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

from tools.part import rename_ref_slots as rr  # noqa: E402

OUTFIT = "和服"


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.asset = self.root / "千恋万花-丛雨"
        self.ref = self.asset / OUTFIT / "参考图"
        (self.ref / "原始立绘").mkdir(parents=True)
        (self.ref / "原始立绘" / "立绘.png").write_bytes(b"x")
        (self.ref / "views").mkdir()
        (self.ref / "views" / "front.png").write_bytes(b"x")
        self.js = self.asset / "asset.json"
        self.js.write_text(json.dumps({"refs": {"outfits": {OUTFIT: {
            "character_art": f"{OUTFIT}/参考图/原始立绘/立绘.png",
            "views": {"front": f"{OUTFIT}/参考图/views/front.png"}}}}},
            ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self):
        self._td.cleanup()

    def data(self):
        return json.loads(self.js.read_text(encoding="utf-8"))


class T1_改名(_Base):
    def test_dirs_renamed_and_pointers_follow(self):
        rr.run(self.root, write=True)
        self.assertTrue((self.ref / "权威源立绘" / "立绘.png").is_file())
        self.assertTrue((self.ref / "三视图输入源" / "front.png").is_file())
        self.assertFalse((self.ref / "原始立绘").exists())
        d = self.data()
        o = d["refs"]["outfits"][OUTFIT]
        self.assertEqual(o["character_art"], f"{OUTFIT}/参考图/权威源立绘/立绘.png")
        self.assertEqual(o["views"]["front"], f"{OUTFIT}/参考图/三视图输入源/front.png")
        # 指针改完必须真的指得到
        for rel in (o["character_art"], o["views"]["front"]):
            self.assertTrue((self.asset / rel).is_file(), rel)

    def test_ledger_is_dir_level(self):
        rr.run(self.root, write=True)
        arch = self.data()["files"]["archived"]
        self.assertEqual(arch[f"千恋万花-丛雨/{OUTFIT}/参考图/原始立绘/"],
                         f"千恋万花-丛雨/{OUTFIT}/参考图/权威源立绘/")
        self.assertIn(f"千恋万花-丛雨/{OUTFIT}/参考图/views/", arch)

    def test_dry_run_touches_nothing(self):
        rr.run(self.root, write=False)
        self.assertTrue((self.ref / "原始立绘" / "立绘.png").is_file())
        self.assertEqual(self.data()["refs"]["outfits"][OUTFIT]["character_art"],
                         f"{OUTFIT}/参考图/原始立绘/立绘.png")

    def test_existing_target_is_not_overwritten(self):
        (self.ref / "权威源立绘").mkdir()
        (self.ref / "权威源立绘" / "别的.png").write_bytes(b"y")
        rr.run(self.root, write=True)
        self.assertTrue((self.ref / "原始立绘" / "立绘.png").is_file())   # 冲突时原地不动
        self.assertTrue((self.ref / "权威源立绘" / "别的.png").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
