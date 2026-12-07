# -*- coding: utf-8 -*-
"""test_skillxref.py — 技能卡（预期）↔ 执行层（实际）对账的快照测试。

为什么这么写：这条链**现在就是断的**（U1 四件事只有 s3gate 能落账、deliver 不拦拆件）。
断言「无落差」只会得到一个长期红测试，然后被无视。所以这里锁的是**缺口清单本身**：
缺口少一条 = 有人把通道接上了 → 测试红，提醒来更新快照与文档措辞。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import run  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

# 2026-12-06 晚实测缺口（docs/818）。接上一条就改这里。
# 12-07 更正：rigfit 从来不是「没通道」——它经 s3gate ④ 段直搬进 checks.s3gate 再走
# `--s3gate` 进账（真读数由 test_ledger_reach.py 验）。只剩 texprobe 真没有账。
LEDGER_GAPS = ["texprobe"]
EVIDENCE_NO_WRITER = []
DELIVER_HAS_SPLIT = True


class T(unittest.TestCase):
    def setUp(self):
        self.r = run.skill_xref_report()

    def test_snapshot_ledger_gaps(self):
        self.assertEqual(self.r["ledger_gaps"], LEDGER_GAPS,
                         "U1 落账通道变了：更新本快照 + u1-pre-bind-check.md")

    def test_snapshot_evidence_without_writer(self):
        self.assertEqual(self.r["evidence_without_producer"], EVIDENCE_NO_WRITER,
                         "checks.split 有了写入者（或卡片不再提它）：更新快照")

    def test_snapshot_deliver_chain(self):
        self.assertEqual(bool(self.r["deliver_gaps"]), not DELIVER_HAS_SPLIT,
                         "deliver 链加了拆件闸：更新快照 + s6-verify.md")

    def test_commands_all_exist(self):
        """这一条必须是绿的：卡里写的子命令都得真存在，否则读者照抄会炸。"""
        self.assertEqual(self.r["cmd_missing"], [])

    def test_verdicts_all_documented(self):
        """s6 判词表要覆盖 status_scan 的每个 return。"""
        self.assertEqual(self.r["verdict_missing"], [])


if __name__ == "__main__":
    ensure_utf8_stdio()
    unittest.main()
