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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import manifest as mf  # noqa: E402
from rigcheck_tools import DELIVER_CHAIN  # noqa: E402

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

mf_src = (HERE / "manifest.py").read_text(encoding="utf-8")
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

run_src = (HERE / "run.py").read_text(encoding="utf-8")
check("deliver 有 1/5 拆件闸", "1/5 拆件闸" in run_src)
check("拆件 FAIL 拒绝交付", "SPLIT_FAIL" in run_src and "拒绝交付：拆件形态未过门" in run_src)
check("拆件闸在结构闸门之前",
      run_src.index("1/5 拆件闸") < run_src.index("2/5 结构闸门"))
check("两条交付路径都透传拆件读数",
      run_src.count('_flag["split"], str(split_rep)') == 2,
      str(run_src.count('_flag["split"], str(split_rep)')))
check("步号连贯（1..5/5 都在）", all(("%d/5" % i) in run_src for i in range(1, 6)))
check("没有残留 4 步制的旧步号", "2/4 绑定" not in run_src and "4/4 动作" not in run_src)


# ── 显式豁免（2026-12-06 真跑后补）：FAIL 不许静默放行，也不许把存量件一刀切死 ──
from run import split_waiver_check  # noqa: E402

okw, waived, missing, err = split_waiver_check(["G3", "G4"], "g3, G4", "单图集拆不出材质")
check("小写/空格豁免也认", okw and waived == ["G3", "G4"], str(waived))
check("覆盖不全拒绝", split_waiver_check(["G3", "G4"], "G3", "x")[2] == ["G4"])
check("没写原因拒绝", split_waiver_check(["G3"], "G3", " ")[3].startswith("--split-waiver"))
check("没给豁免就拒绝", split_waiver_check(["G3"], "", "x")[3] == "没有 --split-waiver")
check("全 PASS 不需要豁免", split_waiver_check([], "", "")[0])

blk_w = mf.split_block({"verdict": "SPLIT_FAIL", "stats": {}, "codes": [],
                        "waiver": {"codes": ["g4", "G3"], "note": " 单图集 "}})
check("豁免进 checks.split.waiver", blk_w["waiver"] == {"codes": ["G3", "G4"], "note": "单图集"},
      str(blk_w.get("waiver")))
_no_w = mf.split_block({"verdict": "SPLIT_PASS", "stats": {}})
check("没有豁免就不写空壳键", "waiver" not in _no_w, str(sorted(_no_w)))

check("deliver 有豁免注入", 'sgd["waiver"] = {"codes": _waived' in run_src)
check("豁免自动进 known_limits", '_extra_notes.append("拆件闸豁免' in run_src)
check("parser 有 --split-waiver / --split-note",
      '"--split-waiver"' in run_src and '"--split-note"' in run_src)

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（拆件环/落账/拒绝交付/步号）" % OK)
