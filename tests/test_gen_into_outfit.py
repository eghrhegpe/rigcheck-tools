# -*- coding: utf-8 -*-
"""test_gen_into_outfit.py — 生成源降层的回归（2026-12-03）。

钉住三条：
1. 单服装资产 → 生成源（…）/ 搬到 服装/生成源（…）/，账上留目录级键；
2. 多服装资产 → 一律不动（生成源属于哪件要靠人认）；
3. 目标已存在 → 不覆盖。

跑法：python test_gen_into_outfit.py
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

from tools.asset import gen_into_outfit as g  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def asset(self, name: str, outfits, gens=("生成源（tripo3d-p2）",)) -> Path:
        ad = self.root / name
        ad.mkdir()
        for o in outfits:
            (ad / o / "参考图").mkdir(parents=True)
        for s in gens:
            (ad / s).mkdir()
            (ad / s / "x.obj").write_text("x", encoding="utf-8")
        (ad / "asset.json").write_text(json.dumps({"asset": name, "files": {}}),
                                       encoding="utf-8")
        return ad


class TestPlan(_Base):
    def test_single_outfit(self):
        ad = self.asset("千恋万花-蕾娜", ["和服"])
        moves = g.plan(ad)
        self.assertEqual([(s.name, d) for s, d in moves],
                         [("生成源（tripo3d-p2）", ad / "和服" / "生成源（tripo3d-p2）")])

    def test_multi_outfit_untouched(self):
        ad = self.asset("千恋万花-丛雨", ["校服", "和服"])
        self.assertEqual(g.plan(ad), [])

    def test_no_outfit_untouched(self):
        ad = self.asset("千恋万花-莲", [])
        self.assertEqual(g.plan(ad), [])

    def test_workdir_is_not_outfit(self):
        """`_待分线（无服装token）` 没有 参考图/，不能当服装层。"""
        ad = self.asset("千恋万花-朝武芳乃", [])
        (ad / "_待分线（无服装token）").mkdir()
        self.assertEqual(g.plan(ad), [])

    def test_target_exists_no_clobber(self):
        ad = self.asset("闪耀星骑士-百可花", ["和服"])
        (ad / "和服" / "生成源（tripo3d-p2）").mkdir()
        self.assertEqual(g.plan(ad), [])


class TestApply(_Base):
    def test_moves_and_ledgers(self):
        ad = self.asset("樱花云-所长", ["常服"])
        g.apply(ad, g.plan(ad))
        self.assertTrue((ad / "常服" / "生成源（tripo3d-p2）" / "x.obj").is_file())
        self.assertFalse((ad / "生成源（tripo3d-p2）").exists())
        arch = json.loads((ad / "asset.json").read_text(encoding="utf-8"))["files"]["archived"]
        self.assertEqual(arch["樱花云-所长/生成源（tripo3d-p2）/"],
                         "樱花云-所长/常服/生成源（tripo3d-p2）/")

    def test_no_asset_json_is_noop(self):
        ad = self.asset("no-json", ["和服"])
        (ad / "asset.json").unlink()
        self.assertEqual(g.apply(ad, g.plan(ad)), 0)
        self.assertTrue((ad / "生成源（tripo3d-p2）").is_dir())


if __name__ == "__main__":
    unittest.main(verbosity=2)
