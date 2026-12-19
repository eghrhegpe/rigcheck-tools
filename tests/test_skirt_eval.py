# -*- coding: utf-8 -*-
"""test_skirt_eval.py — 第二组判据（裙：拖/僵/撕/穿/静止）外置的等价测试。

oracle 是 `skirt_verdict.py` 旧内联逻辑的抄本（drag 1.6/1.9、stiff 3.0/1.5、
tear 走 SM.verdict_of(warn_ratio=1.5, over_frac=0.005)、poke 30/50、
rest>1.0 只 WARN）。要求：
  · 12 个定点 + 300 组随机，cards 的 (name,state) 与 level 全等；
  · 撕的三档常数来自 JSON——改 warn_ratio 能把 WARN 翻成 FAIL；
  · 无 spring / 穿透不适用时判 N/A，不报假绿也不判死。
"""
from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import criteria as C  # noqa: E402
from skirt import skirt_eval as SE    # noqa: E402

CRIT = HERE / "criteria" / "skirt_verdict.json"


# ── oracle：旧内联逻辑抄本 ────────────────────────────────────
def legacy_tear(max_mm, over_gate, n_edges, gate, warn_ratio=1.5, over_frac=0.005):
    if max_mm <= gate:
        return "PASS"
    if max_mm <= warn_ratio * gate and over_gate <= max(1, int(over_frac * n_edges)):
        return "WARN"
    return "FAIL"


def legacy(rest, drag, turn, has_spring, tear_max, over_gate, n_edges, gate,
           pen_points, pen_ok):
    def state(ok, warn):
        return "PASS" if ok else ("WARN" if warn else "FAIL")

    cards = [("拖", state(drag <= 1.6, drag <= 1.9))]
    cards.append(("僵", state(turn >= 3.0, turn >= 1.5) if has_spring else "N/A"))
    cards.append(("撕", legacy_tear(tear_max, over_gate, n_edges, gate)))
    cards.append(("穿", state(pen_points <= 30, pen_points <= 50) if pen_ok else "N/A"))
    if any(s == "FAIL" for _, s in cards):
        level = "FAIL"
    elif any(s == "WARN" for _, s in cards) or rest > 1.0:
        level = "WARN"
    else:
        level = "PASS"
    return cards, level


def kw(**over):
    a = dict(rest_mm_max=0.3, drag_ratio=1.4, turn_own_mm=4.0, has_spring=True,
             tear_mm_max=2.0, tear_p99=1.0, tear_big=0, tear_gate=6.0,
             over_gate_edges=0, n_edges=4000, exempt_edges=12, exempt_max_mm=1.9,
             eff_max_mm=2.0, pen_points=4, pen_src="裙骨摆角", pen_ok=True)
    a.update(over)
    return a


class Equivalence(unittest.TestCase):
    CASES = {
        "ok": kw(),
        "rest_only": kw(rest_mm_max=3.0),
        "drag_warn": kw(drag_ratio=1.7),
        "drag_fail": kw(drag_ratio=2.2),
        "stiff_warn": kw(turn_own_mm=2.0),
        "stiff_fail": kw(turn_own_mm=0.8),
        "no_spring": kw(has_spring=False, turn_own_mm=0.0),
        "tear_warn": kw(tear_mm_max=6.2, over_gate_edges=3),
        "tear_fail_big": kw(tear_mm_max=9.5, over_gate_edges=3),
        "tear_fail_many_edges": kw(tear_mm_max=6.2, over_gate_edges=200),
        "poke_warn": kw(pen_points=37),
        "poke_fail": kw(pen_points=61),
        "pen_na": kw(pen_ok=False, pen_points=0),
        "rest_warn_beats_clean_cards": kw(rest_mm_max=1.4),
    }

    def test_fixed_cases(self):
        for name, a in self.CASES.items():
            with self.subTest(name):
                r = SE.judge(**a)
                want_cards, want_level = legacy(
                    a["rest_mm_max"], a["drag_ratio"], a["turn_own_mm"], a["has_spring"],
                    a["tear_mm_max"], a["over_gate_edges"], a["n_edges"], a["tear_gate"],
                    a["pen_points"], a["pen_ok"])
                self.assertEqual([(c["name"], c["state"]) for c in r["cards"]], want_cards)
                self.assertEqual(r["level"], want_level)

    def test_random_300(self):
        rng = random.Random(20261212)
        bad = []
        for _ in range(300):
            a = kw(rest_mm_max=rng.choice([0.0, 0.9, 1.5]),
                   drag_ratio=rng.uniform(0.8, 2.6),
                   turn_own_mm=rng.uniform(0.0, 6.0),
                   has_spring=rng.random() > 0.2,
                   tear_mm_max=rng.uniform(0.5, 12.0),
                   over_gate_edges=rng.choice([0, 2, 40, 500]),
                   n_edges=rng.choice([400, 4000]),
                   tear_gate=rng.choice([4.0, 6.0, 8.0]),
                   pen_points=rng.choice([0, 25, 35, 55, 80]),
                   pen_ok=rng.random() > 0.15)
            r = SE.judge(**a)
            want_cards, want_level = legacy(
                a["rest_mm_max"], a["drag_ratio"], a["turn_own_mm"], a["has_spring"],
                a["tear_mm_max"], a["over_gate_edges"], a["n_edges"], a["tear_gate"],
                a["pen_points"], a["pen_ok"])
            got = ([(c["name"], c["state"]) for c in r["cards"]], r["level"])
            if got != (want_cards, want_level):
                bad.append((got, (want_cards, want_level), a))
        self.assertEqual(bad, [], f"{len(bad)} 组不一致，首例 {bad[:1]}")


class Swappable(unittest.TestCase):
    def test_tear_warn_ratio_comes_from_json(self):
        """撕的 1.5 倍 WARN 区间来自 JSON：改成 1.0，同一读数从 WARN 变 FAIL。"""
        a = kw(tear_mm_max=6.2, over_gate_edges=3, n_edges=4000, tear_gate=6.0)
        self.assertEqual(SE.judge(**a)["level"], "WARN")
        doc = json.loads(CRIT.read_text(encoding="utf-8"))
        doc["params"]["tear"]["warn_ratio"] = 1.0
        crit = C.load_json(doc)
        self.assertEqual(SE.judge(crit=crit, **a)["level"], "FAIL")

    def test_poke_limits_swappable(self):
        doc = json.loads(CRIT.read_text(encoding="utf-8"))
        for r in doc["rules"]:
            if r["id"] == "poke":
                r["terms"][0]["limit"] = 100
                r["warn_limit"] = 120
        crit = C.load_json(doc)
        self.assertEqual(SE.judge(crit=crit, **kw(pen_points=61))["level"], "PASS")

    def test_fingerprint_is_12_hex(self):
        r = SE.judge(**kw())
        self.assertRegex(r["criteria_hash"], r"^[0-9a-f]{12}$")


class Bodies(unittest.TestCase):
    def test_card_bodies_keep_numbers(self):
        r = SE.judge(**kw(drag_ratio=1.73, pen_points=37, tear_mm_max=6.24, tear_p99=3.1))
        body = {c["name"]: c["body"] for c in r["cards"]}
        self.assertIn("1.73", body["拖"])
        self.assertIn("37", body["穿"])
        self.assertIn("6.2", body["撕"])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
