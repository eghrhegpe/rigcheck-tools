# -*- coding: utf-8 -*-
"""test_deliver_split_gate.py — 交付链第 1 步的拆件闸不许被下一个人拿掉

背景：`skillxref` ④ 点过名——deliver 链原来只有 gate/deform/anim，
U1 的拆件门 FAIL 也照交。这一轮把「拆件闸」做成交付第一步并落 `checks.split`。
本测试钉的是**结构**（不是跑 Blender）：表里有这环、report/flag 对得上、
`split_block` 只保留非 PASS 行、`run.py` 里 FAIL 会 return 1。
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.asset import manifest as mf  # noqa: E402
from rigcheck_tools import DELIVER_CHAIN  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK, BAD = 0, []


def check(n, c, d=""):
    global OK
    if c:
        OK += 1
    else:
        BAD.append((n, d))


roles = {c["role"]: c for c in DELIVER_CHAIN}
check("拆件环在交付链里", "split" in roles, str(list(roles)))
check("拆件环排第一", DELIVER_CHAIN[0]["role"] == "split", DELIVER_CHAIN[0]["role"])
_split_ring = roles["split"] if "split" in roles else {"probe": None}
check("拆件环用 split_gate", _split_ring["probe"] == "split_gate")
check("拆件报告后缀不撞", len({c["report"] for c in DELIVER_CHAIN}) == len(DELIVER_CHAIN))

mf_src = (HERE / "tools/asset/manifest.py").read_text(encoding="utf-8")
check("manifest 有 --split", 'add_argument("--split"' in mf_src)
check("manifest 把 split 写进 checks", 'checks_new["split"] = split_block(sgd)' in mf_src)
check("manifest 对 --split 做必需字段护栏", '"--split": ("--split", sgd, ("verdict", "stats"))' in mf_src)

blk = mf.split_block({"verdict": "SPLIT_FAIL", "split_gate_rev": 6, "file": "/x/y/blend.blend",
                      "stats": {"parts": 3, "max_vert_share": 0.52},
                      "codes": [{"code": "G1", "level": "ERROR", "msg": "整模"},
                                {"code": "G2", "level": "PASS", "msg": "ok"}]})
check("verdict 原样", blk["verdict"] == "SPLIT_FAIL")
check("工具版本记进 tool_rev", blk["tool_rev"] == 6)
check("文件名只留 basename", blk["file"] == "blend.blend")
check("统计原样保留", blk["stats"]["parts"] == 3)
check("只留非 PASS 行", [c["code"] for c in blk["codes"]] == ["G1"], str(blk["codes"]))
check("空 codes 不炸", mf.split_block({"verdict": "SPLIT_PASS", "stats": {}})["codes"] == [])

run_src = (HERE / "workflows" / "delivery" / "delivery.py").read_text(encoding="utf-8")
check("deliver 有 1/5 拆件闸", "1/5 拆件闸" in run_src)
check("拆件 FAIL 拒绝交付", "SPLIT_FAIL" in run_src and "拒绝交付：拆件形态未过门" in run_src)
check("拆件闸在结构闸门之前",
      run_src.index("1/5 拆件闸") < run_src.index("2/5 结构闸门"))
check("两条交付路径都透传拆件读数",
      run_src.count('_flag["split"], str(split_rep)') == 2,
      str(run_src.count('_flag["split"], str(split_rep)')))
check("步号连贯（1..5/5 都在）", all(("%d/5" % i) in run_src for i in range(1, 6)))
check("没有残留 4 步制的旧步号", "2/4 绑定" not in run_src and "4/4 动作" not in run_src)


# ── 不开豁免口（2026-12-06 定）：没拆件的件不许「点名放行」──
# 曾加过 --split-waiver/--split-note（点名 code + 写原因），真机一跑发现存量件几乎全
# SPLIT_FAIL，若给豁免口等于把闸门整体作废；用户定调「拆件都没做，没什么可豁免的」。
check("没有 --split-waiver 逃生口", "split_waiver" not in run_src and "--split-waiver" not in run_src)
check("没有 waiver 进台账的口子", "waiver" not in mf_src)
check("FAIL 仍然 return 1 拒交", "return 1" in run_src[run_src.index("1/5 拆件闸"):])

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（拆件环/落账/拒绝交付/步号）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
