"""test_ik_dual_side — IK 体检台账必须按双侧取读数（2026-12-10，快照钉）

**为什么有它**：`P0 链弯台账` 第二块 25 件「IK 驱动下的绑定体检」原样只填了 L 侧读数
（ratio_L / p99 / max / 闭合 全是 res["L"]），R 侧更差的值一处没进表。用
`.work/tripo_image_mode_2026-12-09/knee_rebind/ik_targets.json`（逐侧原始读数）复算：
25 件里 11 件 R 侧越线，其中 5 件在原台账里被判「合格」——只因为右腿没看。

**口径**：双侧口径 = 取 (p99, max) 更差的那一侧整组值，再判
`p99 > 1.20` 或 `max > 2.00`（台账 A17 原文：max 可到 2.0 但要单列，>2 基本是 STRETCH_TO 没关）。
任一侧缺读数 → NA（无脚部顶点，测不了）。

**本测试钉两件事**：
  1) `dual_worst()` 对 25 件快照给出 13 PASS / 11 FAIL / 1 NA（与台账 L/M/N 列一致）；
  2) worst 选取真是「取大者」，不是「有就取 R」也不是「取 L」。
快照文件不在盘（.work 被清）时跳过并在 stdout 明说，不伪装通过。
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rigcheck_util import dual_worst

ROOT = Path(__file__).resolve().parents[1]   # _rigcheck：.work 住这里，别依赖 cwd
SNAPSHOT = ROOT / ".work/tripo_image_mode_2026-12-09/knee_rebind/ik_targets.json"


class TestDualWorst(unittest.TestCase):
    def test_basic_picks_worse_side(self):
        L = {"stretch_p99": 1.168, "stretch_max": 1.510}
        R = {"stretch_p99": 1.206, "stretch_max": 2.302}
        d = dual_worst(L, R)
        self.assertEqual(d["worst_side"], "R", d)
        self.assertAlmostEqual(d["worst_p99"], 1.206, places=3)
        self.assertAlmostEqual(d["worst_max"], 2.302, places=3)
        self.assertEqual(d["verdict"], "FAIL", d)

    def test_left_worse_wins(self):
        L = {"stretch_p99": 1.175, "stretch_max": 7.328}
        R = {"stretch_p99": 1.005, "stretch_max": 1.550}
        d = dual_worst(L, R)
        self.assertEqual(d["worst_side"], "L", d)
        self.assertEqual(d["verdict"], "FAIL", d)

    def test_both_clean_passes(self):
        L = {"stretch_p99": 1.181, "stretch_max": 1.437}
        R = {"stretch_p99": 1.154, "stretch_max": 1.416}
        d = dual_worst(L, R)
        self.assertEqual(d["worst_side"], "L", d)
        self.assertEqual(d["verdict"], "PASS", d)

    def test_missing_side_is_na(self):
        L = {"stretch_p99": 1.0, "stretch_max": 1.0}
        self.assertEqual(dual_worst(L, None)["verdict"], "NA")

    def test_snapshot_counts(self):
        if not SNAPSHOT.exists():
            # 必须走 skipTest 而不是 print+return：后者在报告里是「通过」，
            # 等于把这个用例变成永远绿的装饰（2026-12-13 实测）。
            self.skipTest(f"快照不在盘：{SNAPSHOT}（.work 已清）")
        data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        counts = {"PASS": 0, "FAIL": 0, "NA": 0}
        got = {}
        for rec in data:
            name = Path(rec["file"]).name
            if name == "congyu_tpose_p2_bind.blend":
                continue  # 台账 25 行不含（该件两侧都无读数）
            d = dual_worst(rec.get("L") or {}, rec.get("R") or {})
            counts[d["verdict"]] += 1
            got[name] = d
        self.assertEqual(counts, {"PASS": 11, "FAIL": 13, "NA": 1}, counts)
        # 只看左腿会漏：这件的 max 全在右腿
        self.assertIn("max R=3.141", " ".join(got["congyu_jindoufu_v4.blend"]["reasons"]))
        # 跟手度单侧塌陷：左 1.270，拉伸四条其实都过
        d = got["congyu_sym_animated.blend"]
        self.assertEqual(d["verdict"], "FAIL")
        self.assertTrue(any("跟手度 L=1.270" in r for r in d["reasons"]), d["reasons"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
