# -*- coding: utf-8 -*-
"""test_pair_readout_name — Δ 读数文件名的字节预算（docs/1097）。

为什么有它：`_diff_<A>__<B>.json` 把两条变体 stem 拼在一起，两套服装前缀叠加后单段
到过 290+ 字节，超过 ext4 NAME_MAX=255，文件根本落不了盘（2026-12-07 小春甜品店服
实测 273/289 字节两个，git pull 直接 ENAMETOOLONG）。本测试钉三件事：
  1) 预算内一个字节都不改（存量文件名契约不能动）；
  2) 超预算时结果 ≤200 字节、仍是 `_diff_*.json`；
  3) 前缀相同的两条 stem 不会撞名（截头后靠尾部 + 哈希区分）。

用法：python _rigcheck\\test_pair_readout_name.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio, pair_readout_name   # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)


PREFIX = "千恋万花-鞍马小春__甜品店服__生成源（tripo3d-p2）__智能网格__"
A = PREFIX + "小春六花-甜品店服-头4_副本-v2"
B = PREFIX + "小春六花-甜品店服-下2_副本-v1"
C = "千恋万花-鞍马小春__甜品店服__生成源（tripo3d-p2）__贴图生成（tripo3d-p2）__小春六花-甜品店服-下2_副本-v1"

# 1) 预算内原样返回（存量契约）
check(pair_readout_name("x-v1", "x") == "_diff_x-v1__x.json", "短名被改写")
check(pair_readout_name("v1__face", "v2__face") == "_diff_v1__face__v2__face.json", "短名分隔符变形")

# 2) 超长：压到预算内，形态不破
long_name = pair_readout_name(A, C)
check(len(long_name.encode("utf-8")) <= 200, f"仍超预算：{len(long_name.encode('utf-8'))}")
check(long_name.startswith("_diff_") and long_name.endswith(".json"), "前后缀被破坏")

# 3) 前缀相同、仅尾部不同的两条 stem 不能撞名
other = pair_readout_name(A, B)
check(long_name != other, "不同配对撞名")

# 4) 幂等
check(pair_readout_name(A, C) == long_name, "同一输入两次结果不一致")
check(pair_readout_name(C, A) != long_name, "a/b 顺序被抹平（方向信息丢失）")

if FAIL:
    for f in FAIL:
        print("FAIL:", f)
    sys.exit(1)
print(f"PASS pair_readout_name（4 组；长名 {len(long_name.encode('utf-8'))} 字节）")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
