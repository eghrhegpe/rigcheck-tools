# -*- coding: utf-8 -*-
"""test_skillnum.py — 绑定技能包旧阶段号残留检查（docs/816）

编号迁移后 `S2/S3/S4/S5` 已不存在于绑定侧：`S2 拆件 → U1`、`S3 绑骨 / S4 权重 → U2`、
`S5 动作 → U3/U4`。正文里若还写「S3 基准件」「回 S2 查拆件」，读者会以为还有这些阶段。

检查器必须**真能检出**——否则它只是又一个「恒空检查器」（docs/1035 假绿同型）。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


def _tree(tmp, text):
    d = Path(tmp) / ".agents" / "skills" / "rig-binding"
    d.mkdir(parents=True)
    (d / "x.md").write_text(text, encoding="utf-8")
    return Path(tmp)


class SkillNum(unittest.TestCase):
    def test_clean_tree_reports_zero(self):
        with tempfile.TemporaryDirectory() as t:
            root = _tree(t, "# 绑定\n\nU1 拆件验收 → U2 绑骨 → U2 绑权 → U3/U4 → S6 交付\n")
            with mock.patch.object(runmod, "ROOT", root):
                self.assertEqual(runmod.skill_num_hits(), [])

    def test_old_stage_number_is_caught(self):
        """改一处就要被检出：S3 绑骨。"""
        with tempfile.TemporaryDirectory() as t:
            root = _tree(t, "# 卡\n\n## S3 绑骨\n\n先摆骨架。\n")
            with mock.patch.object(runmod, "ROOT", root):
                hits = runmod.skill_num_hits()
                self.assertEqual(len(hits), 1)
                self.assertIn("S3 绑骨", hits[0][2])

    def test_exemptions(self):
        """S6 / 带字母的生成侧号 / 「生成侧 S3」都不算残留。"""
        with tempfile.TemporaryDirectory() as t:
            root = _tree(t, "# 卡\n\n- S6 交付验收不变\n- 走 G2 网页 UV 或 G2 拆分→补全，再 G2 网页贴图 贴图\n"
                              "- 生成侧 S3 白模体检要过 g1gate\n- 编号迁移：S3 绑骨 → U2\n")
            with mock.patch.object(runmod, "ROOT", root):
                self.assertEqual(runmod.skill_num_hits(), [])

    def test_real_skill_calls_u1_pre_bind_check(self):
        """现状快照：U1 不是「拆件验收」——它含白模体检/绑前适配/拆件形态/贴图在位。"""
        sk = HERE.parent / ".agents" / "skills" / "rig-binding" / "SKILL.md"
        if not sk.exists():
            self.skipTest("单仓 checkout 没有技能包")
        text = sk.read_text(encoding="utf-8")
        self.assertIn("U1 绑定前检查", text)
        self.assertNotIn("U1 拆件验收", text)

    def test_stage_single_source_is_complete(self):
        """单源表必须六个阶段齐全，且每个都有入口/命令/判词/回退四列（docs/817）。"""
        from rigcheck_util import BIND_STAGES
        self.assertEqual([s["id"] for s in BIND_STAGES],
                         ["G0", "U1", "U2a", "U2b", "U3/U4", "S6"])
        for s in BIND_STAGES:
            for k in ("name", "entry", "cmds", "verdict", "exit"):
                self.assertTrue(s.get(k), f"{s['id']} 缺 {k}")

    def test_real_docs_match_single_source(self):
        """SKILL.md 与 792 的阶段名必须与单源一致（改一处没改全就红）。"""
        from rigcheck_util import BIND_STAGE_NAMES
        for rel in (".agents/skills/rig-binding/SKILL.md",
                    "docs/792-bind_pipeline_sop_2026-12-06.md"):
            p = HERE.parent / rel
            if not p.exists():
                continue
            text = p.read_text(encoding="utf-8")
            for name in BIND_STAGE_NAMES:
                self.assertIn(name, text, f"{rel} 缺阶段「{name}」")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
