# -*- coding: utf-8 -*-
"""tools/weight/judge_sources.py — 把工具产物翻译成判词（轻判目前只有 fix_weights 诊断）。

轻判只做「能证伪」的那半：诊断报告里有冲突顶点 → 判 FAIL（该修）；
没有冲突顶点 → 判 UNKNOWN，**不是 PASS**——这份报告根本没测拖拽，
拿它当绿就是本仓最忌讳的「静默假绿」。UNKNOWN 会被 TieredJudge 当成不绿，
累计到阈值自动升级到重判（五姿 / bind_gate）。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402

import json
from pathlib import Path


GATES = ("g1", "g2", "g2b", "g3", "g4", "g5", "g6", "g6r", "g6t", "g7", "g8", "g9", "g10")
_STATE = {"FAIL": "FAIL", "OK": "PASS", "WARN": "UNKNOWN", "SKIP": "UNKNOWN"}

# 重判的闸门 → 路由签名。只映射「有可执行下一步」的闸；其余留空 → 路由器
# refuse(no_route) 交人，不硬塞一条假动作。
GATE_SIG = {"G6": "bind.STRETCH", "G6T": "bind.STRETCH",
            "G2B": "bind.UNWEIGHTED_VERTS",
            "G6R": "bind.RIGID"}


def _why(gate, blk) -> str:
    if gate == "G6R":
        bits = ["rigid_share=%s%%" % blk.get("rigid_share"),
                "刚体件=%d" % len(blk.get("parts") or [])]
        dom = blk.get("dom_parts") or []
        if dom:
            bits.append("最大单骨 %s %.0f%%/%dv" % (str(dom[0].get("part"))[-4:],
                                                100 * float(dom[0].get("share") or 0),
                                                int(dom[0].get("verts") or 0)))
        return "，".join(bits)
    worst = blk.get("worst") or {}
    if isinstance(worst, dict) and worst and any(isinstance(v, dict) for v in worst.values()):
        # G6 的 worst 按类分桶：{"cloth": {...}}；取第一个非空的桶
        for cls, inner in worst.items():
            if isinstance(inner, dict) and inner:
                worst = dict(inner, klass=cls)
                break
    if isinstance(worst, dict) and worst:
        bits = ["%s=%s" % (k, worst[k]) for k in ("klass", "part", "p999", "max", "abs_p999_mm")
                if worst.get(k) is not None and not isinstance(worst[k], (dict, list))]
        return "，".join(bits) or gate
    for k in ("reason", "mode", "dead", "zero_parts"):
        v = blk.get(k)
        if v:
            return "%s=%s" % (k, str(v)[:80])
    return blk.get("verdict_raw") or gate


def bind_gate_json(path):
    """重判适配器：bind_gate.py --json 的产物 → cards（门号为卡名）。

    FAIL → FAIL；OK → PASS；WARN/SKIP → UNKNOWN（"没测/没判"不许冒充绿）。
    """
    def judge():
        d = read_json(Path(path))
        cards = []
        for g in GATES:
            blk = d.get(g)
            if not isinstance(blk, dict):
                continue
            v = str(blk.get("verdict") or "").upper().split()[0] if blk.get("verdict") else ""
            # G6t 写的是 "FAIL CLOTH"：取首词，别把修饰词当状态
            cards.append({"name": g.upper(), "state": _STATE.get(v, "UNKNOWN"),
                          "why": _why(g.upper(), blk)})
        top = str(d.get("verdict") or "").upper().split()[0] if d.get("verdict") else ""
        if top == "FAIL" and not any(c["state"] == "FAIL" for c in cards):
            # 总判 FAIL 但门级没证据：多半是 json 少导出了一道门（实见：G6r 未导出）。
            # 绝不能让"没有 FAIL 卡"被当成绿。
            cards.append({"name": "VERDICT", "state": "FAIL",
                          "why": "总判 FAIL 但无门级 FAIL 证据（json 缺门？）"})
        return {"cards": cards, "verdict": d.get("verdict"), "source": str(path)}
    return judge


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
        d = read_json(fp)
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
