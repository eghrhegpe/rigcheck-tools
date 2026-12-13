# -*- coding: utf-8 -*-
"""gate 判词必须带「去哪看」——`where` 字段的契约。

背景：查看器想把红条点成 3D 高亮，但 finding 只有 level/code/msg，没有骨名或顶点号，
前端无从定位。几何信息闸门本来就算过（权重和 / 零权重顶点 / 骨质量），只是没落盘。

契约：
- `where` 是可选字段，只在能定位时出现（读不了就老实没有，不编占位）；
- 顶点号是**全件全局**索引（多 primitive 时不重复、不越界）；
- 样例只取前 64 个，总数在 `count` 里——JSON 体积不能被一条病撑爆；
- 三钱组（rig_families）的判词也要带 bones，否则 TOO_DOMINANT 还是不知道是哪根骨。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

DEMO = TOOLS / "fixtures" / "demo" / "demo_bad_rig.glb"
CAP = 64


class TestWhere(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from glb.glb_gate import gate
        cls.rec = gate(str(DEMO))
        cls.by_code = {}
        for f in cls.rec["findings"]:
            cls.by_code.setdefault(f["code"], f)

    def test_unweighted_has_global_vertex_ids(self):
        f = self.by_code["UNWEIGHTED_VERTS"]
        w = f.get("where") or {}
        self.assertEqual(w.get("count"), 8)
        verts = w.get("verts") or []
        self.assertTrue(verts, "零权重顶点必须给出至少一个索引")
        self.assertLessEqual(len(verts), CAP)
        n = int(self.rec["vertices"])
        self.assertTrue(all(0 <= v < n for v in verts), f"索引越界：{verts} / 顶点 {n}")

    def test_weight_sum_rows_are_global(self):
        f = self.by_code["WEIGHT_SUM"]
        w = f.get("where") or {}
        self.assertEqual(w.get("count"), 32)
        rows = w.get("rows") or []
        self.assertLessEqual(len(rows), CAP)
        self.assertTrue(all(0 <= v < int(self.rec["vertices"]) for v in rows))

    def test_too_dominant_names_the_bone(self):
        f = self.by_code["TOO_DOMINANT"]
        w = f.get("where") or {}
        self.assertEqual(w.get("bones"), ["demo_joint_a"])

    def test_empty_chain_names_family_bones(self):
        f = self.by_code.get("EMPTY_CHAIN")
        if not f:                                  # 样例若哪天改成有完整链，这条自然跳过
            self.skipTest("样例没有 EMPTY_CHAIN")
        w = f.get("where") or {}
        # 族名一定要在（定位到哪条链）；骨名列表可能为空——骨架里本来就没有该族的骨，
        # 这时「没有可高亮的骨」是事实，不该编造骨名。
        self.assertTrue(w.get("family"), "整族零权重必须带族名")
        self.assertIsInstance(w.get("bones"), list, "bones 必须是列表（可为空）")

    def test_where_absent_means_unknown(self):
        # 读不了就不该有 where：PARSE / 文件级判词没有定位信息
        for code in ("RIG_NO_SKIN", "RIG_NO_JOINTS"):
            f = self.by_code.get(code)
            if f:
                self.assertNotIn("where", f, f"{code} 不该凭空给定位")


if __name__ == "__main__":
    unittest.main(verbosity=2)
