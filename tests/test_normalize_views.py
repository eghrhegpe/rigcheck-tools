# -*- coding: utf-8 -*-
"""test_normalize_views.py — 三视图拆分规范化的回归（2026-12-03；2026-12-31 起合集只报不搬）。

三件事：
1. 方向词优先于姿势词：`T姿势_back.png` 是背面 T 姿，归 back，不是 tpose；
2. 合集（`三视图.png`）只报不动：留在 三视图输入源/ 原地，不搬 整件三视图/、不进 refs.views
   （2026-12-31 起拼图只减不增，整件三视图/ 为历史核读槽）；
3. 同视角撞名不覆盖，原地不动等人决定。

跑法：python test_normalize_views.py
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

from normalize import normalize_views as nv  # noqa: E402

OUTFIT = "和服"


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.asset = self.root / "千恋万花-丛雨"
        self.views = self.asset / OUTFIT / "参考图" / "三视图输入源"
        self.views.mkdir(parents=True)
        self.js = self.asset / "asset.json"
        self.js.write_text(json.dumps({"refs": {"outfits": {OUTFIT: {}}}}, ensure_ascii=False),
                           encoding="utf-8")

    def tearDown(self):
        self._td.cleanup()

    def pic(self, name):
        p = self.views / name
        p.write_bytes(b"x")
        return p

    def data(self):
        return json.loads(self.js.read_text(encoding="utf-8"))


class T1_认词(unittest.TestCase):
    def test_direction_beats_pose(self):
        self.assertEqual(nv.classify("角色_T姿势_back"), "back")
        self.assertEqual(nv.classify("角色-T姿态"), "tpose")
        self.assertEqual(nv.classify("角色-三视图"), "sheet")
        self.assertEqual(nv.classify("角色-心愿-T"), "tpose")
        self.assertIsNone(nv.classify("角色-封面"))

    def test_chinese_synonyms(self):
        self.assertEqual(nv.classify("正面_4k"), "front")
        self.assertEqual(nv.classify("侧面_4k"), "left")
        self.assertEqual(nv.classify("背面_4k"), "back")


class T2_改名(_Base):
    def test_rename_move_and_rebuild_refs(self):
        self.pic("角色_T姿势_back.png")
        self.pic("正面.png")
        nv.run(self.root, write=True)
        self.assertTrue((self.views / "back.png").is_file())
        self.assertTrue((self.views / "front.png").is_file())
        self.assertTrue((self.asset / OUTFIT / "参考图" / "整件三视图" / "正面.png").exists() is False)
        v = self.data()["refs"]["outfits"][OUTFIT]["views"]
        self.assertEqual(set(v), {"back", "front"})
        for rel in v.values():
            self.assertTrue((self.asset / rel).is_file(), rel)

    def test_sheet_reported_not_moved(self):
        self.pic("丛雨-和服-三视图.png")
        nv.run(self.root, write=True)
        # 合集留在输入源原地（只报不动），不新建/不搬 整件三视图/
        self.assertTrue((self.views / "丛雨-和服-三视图.png").is_file())
        self.assertFalse((self.asset / OUTFIT / "参考图" / "整件三视图").exists())
        self.assertEqual(self.data()["refs"]["outfits"][OUTFIT]["views"], {})
        self.assertNotIn("files", self.data())

    def test_conflict_does_not_overwrite(self):
        self.pic("front.png")
        self.pic("正面.png")
        nv.run(self.root, write=True)
        self.assertTrue((self.views / "front.png").is_file())
        self.assertTrue((self.views / "正面.png").is_file())   # 撞名的不动

    def test_dry_run_touches_nothing(self):
        self.pic("正面.png")
        nv.run(self.root, write=False)
        self.assertTrue((self.views / "正面.png").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
