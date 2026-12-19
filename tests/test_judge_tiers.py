# -*- coding: utf-8 -*-
"""test_judge_tiers.py — 判词成本分级（TDD：先红后绿）。

轻判秒级（单工具诊断）、重判分钟级（五姿 + bind_gate）。循环里每轮都跑重判
等于把一次体检做成每帧体检。规则：

    1) 默认只跑轻判；轻判连红 escalate_after 轮才升级重判
    2) 重判结果按「文件指纹」缓存：文件没动就复用，动了立刻回到轻判
    3) 轻判绿就永不升级（绿不需要更贵的证据）
    4) 判词里带 tier 字段，账上能看出这轮用的是哪一档
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import judge_tiers as JT  # noqa: E402


def ev(state, tier=None):
    d = {"cards": [{"name": "拖", "state": state}]}
    if tier:
        d["tier"] = tier
    return d


class Counter:
    def __init__(self, state, tier="light"):
        self.n = 0
        self.state = state
        self.tier = tier

    def __call__(self):
        self.n += 1
        return ev(self.state, self.tier)


class Tiers(unittest.TestCase):
    def setUp(self):
        self.fp = {"v": "a"}

    def _mk(self, light, heavy, **kw):
        return JT.TieredJudge([("light", light), ("heavy", heavy)],
                              fingerprint=lambda: self.fp["v"], **kw)

    def test_light_only_while_it_is_green(self):
        l, h = Counter("PASS"), Counter("PASS", "heavy")
        j = self._mk(l, h)
        for _ in range(5):
            self.assertEqual(j()["tier"], "light")
        self.assertEqual(h.n, 0)

    def test_red_escalates_after_n_rounds(self):
        l, h = Counter("FAIL"), Counter("FAIL", "heavy")
        j = self._mk(l, h, escalate_after=2)
        self.assertEqual([j()["tier"] for _ in range(4)],
                         ["light", "light", "heavy", "heavy"])
        self.assertEqual(l.n, 2)          # 触发升级那轮不再白跑轻判
        self.assertEqual(h.n, 1)          # 同一指纹只跑一次重判

    def test_heavy_cached_until_fingerprint_changes(self):
        l, h = Counter("FAIL"), Counter("FAIL", "heavy")
        j = self._mk(l, h, escalate_after=1)
        j(); j(); j()
        self.assertEqual(h.n, 1)          # 文件没动，重判只跑一次
        self.fp["v"] = "b"
        self.assertEqual(j()["tier"], "light")   # 文件动了，回到轻判
        self.assertEqual(h.n, 1)

    def test_fingerprint_change_while_light_red_escalates_again(self):
        l, h = Counter("FAIL"), Counter("FAIL", "heavy")
        j = self._mk(l, h, escalate_after=1)
        j(); j()
        self.assertEqual(h.n, 1)
        self.fp["v"] = "c"
        self.assertEqual(j()["tier"], "light")   # 新文件先重新体检一轮
        self.assertEqual(j()["tier"], "heavy")   # 还红，才升级
        self.assertEqual(h.n, 2)

    def test_verdict_carries_tier(self):
        j = self._mk(Counter("FAIL"), Counter("PASS", "heavy"), escalate_after=1)
        self.assertEqual(j()["tier"], "light")
        self.assertEqual(j()["tier"], "heavy")

    def test_single_tier_never_escalates(self):
        l = Counter("FAIL")
        j = JT.TieredJudge([("light", l)], fingerprint=lambda: "x", escalate_after=1)
        for _ in range(3):
            self.assertEqual(j()["tier"], "light")
        self.assertEqual(l.n, 3)

    def test_fingerprint_json_tracks_content_not_mtime(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "g.json"
            p.write_text('{"a":1}', encoding="utf-8")
            a = JT.fingerprint_json(p)
            time.sleep(0.01); p.touch()
            self.assertEqual(JT.fingerprint_json(p), a)      # 摸一下不算变
            p.write_text('{"a":2}', encoding="utf-8")
            self.assertNotEqual(JT.fingerprint_json(p), a)

    def test_fingerprint_json_ignores_generated_timestamp(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "g.json"
            p.write_text('{"generated":"2026-12-12T10:00:00","verts":842}', encoding="utf-8")
            a = JT.fingerprint_json(p)
            time.sleep(0.01)
            p.write_text('{"generated":"2026-12-12T10:00:09","verts":842}', encoding="utf-8")
            self.assertEqual(JT.fingerprint_json(p), a)      # 时间戳不是判词
            p.write_text('{"generated":"2026-12-12T10:00:09","verts":841}', encoding="utf-8")
            self.assertNotEqual(JT.fingerprint_json(p), a)

    def test_fingerprint_json_absent_never_reuses(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nope.json"
            self.assertNotEqual(JT.fingerprint_json(p), JT.fingerprint_json(p))

    def test_unknown_is_not_green_and_escalates(self):
        l = lambda: {"cards": [{"name": "拖", "state": "UNKNOWN"}]}
        h = Counter("PASS", "heavy")
        j = self._mk(l, h, escalate_after=1)
        self.assertEqual(j()["tier"], "light")
        self.assertEqual(j()["tier"], "heavy")     # UNKNOWN 累计 → 升级
        self.assertEqual(h.n, 1)

    def test_unknown_tier_name_is_rejected(self):
        with self.assertRaises(ValueError):
            JT.TieredJudge([("medium", Counter("PASS"))])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
