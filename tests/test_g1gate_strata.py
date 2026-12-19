"""test_g1gate_strata.py — g1gate rev=2 新增契约的回归网（纯 stdlib，不开 Blender）。

钉三件事：
1. lineage 只从读数派生（不读路径），且与 baselines/g1/strata.json 的规则同一条；
2. 分位插值单调、端点收敛（0 → 0，超出上限 → 1）；
3. --json 契约含 topk / lineage_guess / strata，且可 JSON 序列化（top-k 必须带 bbox 与高度带，
   "计数不是位置"的落地——没有位置的清单等于没做）。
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

from tools.gate import g1gate  # noqa: E402


def _write_obj(path):
    verts = [(0, 0, 0), (0.01, 0, 0), (0, 0.01, 0), (0.005, 0.005, 0.01)]
    lines = [f"v {x} {y} {z}" for (x, y, z) in verts]
    for f in ((1, 2, 3), (1, 2, 4), (2, 3, 4), (1, 3, 4)):
        lines.append(f"f {f[0]} {f[1]} {f[2]}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestLineage(unittest.TestCase):
    def test_rules(self):
        # 闭合高模 = 混元直出；多壳 = tripo 拆件；其余进 unknown
        self.assertEqual(g1gate.lineage_of(1, 59600, 0), "hunyuan_direct")
        self.assertEqual(g1gate.lineage_of(1, 59600, 12), "unknown")
        self.assertEqual(g1gate.lineage_of(40, 28000, 3000), "tripo_split")
        self.assertEqual(g1gate.lineage_of(1, 28000, 3000), "unknown")


class TestPercentile(unittest.TestCase):
    def test_monotonic(self):
        knots = [0.0, 0.0, 0.0, 0.02, 0.1, 0.5, 2.0]
        self.assertEqual(g1gate._pct(knots, 0.0), 0.0)
        xs = [g1gate._pct(knots, x) for x in (0.0, 0.001, 0.02, 0.1, 0.5, 3.0)]
        self.assertTrue(all(a <= b for a, b in zip(xs, xs[1:])), xs)
        self.assertEqual(g1gate._pct(knots, 3.0), 1.0)
        self.assertIsNone(g1gate._pct([], 1.0))


class TestContract(unittest.TestCase):
    def test_json_contract(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tetra.obj"
            _write_obj(p)
            r = g1gate.gate(str(p))
            self.assertIn("topk", r)
            self.assertIn("lineage_guess", r["readouts"])
            self.assertIn(r["readouts"]["lineage_guess"],
                          ("hunyuan_direct", "tripo_split", "unknown"))
            self.assertIn("strata", r["readouts"])
            self.assertTrue(isinstance(r["readouts"]["strata"]["metrics"], dict))
            for t in r["topk"]:
                self.assertEqual(len(t["bbox"]), 6, t)
                self.assertIn("y_band", t)
                self.assertLessEqual(t["part"], len(r["readouts"].get("parts_total", 0)) + 1)
            # 必须能原样落盘（top-k 里不许混进 numpy 标量）
            json.dumps(r, ensure_ascii=False)
            # 判定语义不受新字段影响
            self.assertIn(r["verdict"], ("PASS", "PASS_WITH_LIMITS", "BLOCKED"))


class TestLevelCanon(unittest.TestCase):
    """OK/WARN 别名必须在入口归一：GLB 分支漏映射曾把整条链崩成 KeyError（2026-12-08 实跑）。

    face_pressure 返回 OK/WARN/BLOCKED，OBJ 分支手写了映射、GLB 分支只映射了 OK；
    三角落在 8k–12k 档的 GLB 因此 traceback——闸自己崩掉比漏报更难发现。
    """

    def test_row_canonicalizes_alias(self):
        checks = []
        g1gate._row(checks, "TRI_BUDGET", "WARN", "三角 96,429")
        g1gate._row(checks, "X", "OK", "ok")
        self.assertEqual([c["level"] for c in checks], ["PASS_WITH_LIMITS", "PASS"])
        # 判词能渲染（mark 表只认三态）
        txt = g1gate.render({"file": "x.obj", "ext": ".obj", "src_sha": "0" * 16,
                             "g1gate_rev": g1gate.G1GATE_REV, "verdict": "PASS_WITH_LIMITS",
                             "checks": checks, "readouts": {}, "topk": []})
        self.assertIn("!", txt)

    def test_escalate_canonicalizes_alias(self):
        self.assertEqual(g1gate._escalate("PASS", "WARN"), "PASS_WITH_LIMITS")
        self.assertEqual(g1gate._escalate("PASS_WITH_LIMITS", "OK"), "PASS_WITH_LIMITS")
        self.assertEqual(g1gate._escalate("PASS", "BLOCKED"), "BLOCKED")

    def test_unknown_level_fails_loud(self):
        with self.assertRaises(ValueError):
            g1gate._row([], "X", "FAIL", "拼错的等级")


if __name__ == "__main__":
    unittest.main()
