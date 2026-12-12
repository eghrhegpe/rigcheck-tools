# -*- coding: utf-8 -*-
"""judge_sources.py — 把工具产物翻译成判词（轻判目前只有 fix_weights 诊断）。

轻判只做「能证伪」的那半：诊断报告里有冲突顶点 → 判 FAIL（该修）；
没有冲突顶点 → 判 UNKNOWN，**不是 PASS**——这份报告根本没测拖拽，
拿它当绿就是本仓最忌讳的「静默假绿」。UNKNOWN 会被 TieredJudge 当成不绿，
累计到阈值自动升级到重判（五姿 / bind_gate）。
"""
from __future__ import annotations

import json
from pathlib import Path


def fix_weights_report(path, card="拖") -> callable:
    """每轮重读 fix_weights --report 的 JSON（工具会覆盖它）。"""
    def judge():
        fp = Path(path)
        if not fp.is_file():
            # 工具在「无事可修」分支提前 return，报告根本没落盘（fix_weights 现状）。
            # 没报告 ≠ 健康：判 UNKNOWN，交给分级层升级，绝不冒充 PASS。
            return {"cards": [{"name": card, "state": "UNKNOWN",
                               "why": "诊断报告未落盘（工具提前 return）"}],
                    "source": str(path)}
        d = json.loads(fp.read_text(encoding="utf-8"))
        edges = int(d.get("conflict_edges") or 0)
        verts = int(d.get("conflict_verts") or 0)
        if edges or verts:
            state, why = "FAIL", "冲突边 %d / 冲突顶点 %d" % (edges, verts)
        elif d.get("nothing_to_fix"):
            state, why = "UNKNOWN", "工具确认无冲突边（nothing_to_fix），但未测拖拽（不能当绿）"
        else:
            state, why = "UNKNOWN", "报告无冲突边，但未测拖拽（不能当绿）"
        return {"cards": [{"name": card, "state": state, "why": why}],
                "source": str(path)}
    return judge
