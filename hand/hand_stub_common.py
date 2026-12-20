# -*- coding: utf-8 -*-
"""hand_stub_common.py — hand_stub_mound / hand_stub_del 共享的选项与多指选择（纯逻辑）。"""
import numpy as np


def parse_stub_options(o):
    """解析两根 stub 处置脚本共用选项。"""
    return {
        "side": str(o.get("side", "R")).upper()[:1],
        "part": o.get("part"),
        "expect": int(o.get("expect", 5)),
        "save": o.get("save"),
        "json": o.get("json"),
    }


def pick_stub(counts, own, hand, expect):
    """指尖数超过 expect 时选最瘦的指管，返回 (k, 顶点下标集合)；否则 (None, set())。"""
    if len(counts) <= int(expect):
        return None, set()
    k = int(np.argmin(counts))
    hand_set = set(hand)
    return k, {i for i in range(len(own)) if i in hand_set and own[i] == k}