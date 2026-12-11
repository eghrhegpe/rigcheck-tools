# -*- coding: utf-8 -*-
"""test_skillxref.py — 技能卡（预期）↔ 执行层（实际）对账的快照测试。

为什么这么写：U1 曾经只有 s3gate 能落账、texprobe 跑完不留痕。断言「无落差」会得到
一个长期红测试然后被无视，所以这里锁的是**缺口清单本身**：缺口少一条 = 有人把通道
接上了 → 测试红，提醒来更新快照与文档措辞。12-11 texprobe 读数落盘后清单已清零。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

# 2026-12-06 晚实测缺口（docs/818）。接上一条就改这里。
# 12-07 更正：rigfit 从来不是「没通道」——它经 s3gate ④ 段直搬进 checks.s3gate 再走
# `--s3gate` 进账（真读数由 test_ledger_reach.py 验）。
# 12-11 清零：texprobe 改为 `tex_probe --json` 读数落盘（run.py cmd_texprobe），
# 此前是唯一跑完不留痕的 U1 门禁。清单空了，保留本常量是为了「再裂开就红」。
LEDGER_GAPS = []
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
