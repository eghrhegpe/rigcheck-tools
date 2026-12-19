# -*- coding: utf-8 -*-
"""test_refgraph_liveness.py — 死亡证明的四道证据（2026-12-08 快照）

背景：refgraph 只按 import 数判 DEAD，全仓 337 个「DEAD」里绝大多数是人工敲命令的
独立 CLI（inbound=0 是设计）。本测试钉住：只有「零引用 + 零文档 + 不在基线 + 不是入口
+ 无测试点名 + 60 天没动」才允许 RETIRE。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.registry import refgraph as RG  # noqa: E402


def row(name, inbound=0, docs=0):
    return {"name": name, "stem": name[:-3], "loc": 10, "inbound": inbound,
            "tier": "DEAD", "docs": docs, "from": []}


OLD = lambda _n: 400  # noqa: E731


class Gates(unittest.TestCase):
    def test_docs_blocks(self):
        r = RG.liveness([row("asset_rig_frame.py", docs=9)], age_fn=OLD)[0]
        self.assertEqual(r["retire"], "KEEP")

    def test_baseline_blocks(self):
        r = RG.liveness([row("pose_render.py")], age_fn=OLD)[0]
        self.assertTrue(r["evidence"]["baseline"])
        self.assertEqual(r["retire"], "KEEP")

    def test_fresh_blocks(self):
        r = RG.liveness([row("brand_new.py")], age_fn=lambda _n: 3)[0]
        self.assertEqual(r["retire"], "KEEP")

    def test_entry_blocks(self):
        r = RG.liveness([row("pose_shot.py")], age_fn=OLD)[0]
        self.assertTrue(r["evidence"]["entry"])
        self.assertEqual(r["retire"], "KEEP")

    def test_all_clean_retires(self):
        ghost = "zz_" + "no_such_" + "tool" + ".py"   # 名字运行时拼，避免测试自己点名自己
        r = RG.liveness([row(ghost)], age_fn=OLD)[0]
        self.assertEqual(r["retire"], "RETIRE")

    def test_live_inbound_blocks(self):
        r = RG.liveness([row("shot_base.py", inbound=6)], age_fn=OLD)[0]
        self.assertEqual(r["retire"], "KEEP")


if __name__ == "__main__":
    unittest.main(verbosity=2)
