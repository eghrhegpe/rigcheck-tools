# -*- coding: utf-8 -*-
"""reportlib.py — 判据输出的唯一通道：stdout 只放摘要，结构化一律落盘。

为什么单独一个模块：
1) 2026-12-08 实测 `BIND_CONTRACT` 单行 JSON 到 1.9KB 就被 stdout 截断成
   `"affected_bone`，解析直接炸——`--out` 才是可靠通道；
2) 判词编码「层:原因」集中在此，避免各脚本各编一套。

注意：emit 不改变 payload 内容，只统一「打印 + 落盘」这件事。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
import json
from proc_io import write_json  # noqa: E402

LAYERS = ("provenance", "coverage", "bind", "contract", "semantic", "behavior")
STDOUT_LIMIT = 1600


def code(layer, reason):
    """判词编码 '层:原因'。机器可枚举；中文渲染留给人读层。"""
    if layer not in LAYERS:
        raise ValueError(f"未知层 {layer!r}，允许 {LAYERS}")
    return f"{layer}:{reason}"


def emit(tag, payload, out=None, limit=STDOUT_LIMIT):
    """统一输出：stdout 打摘要（可截断），`--out` 落完整 JSON。"""
    txt = json.dumps(payload, ensure_ascii=False)
    print(tag, txt if limit is None else txt[:limit])
    if out:
        write_json(out, payload, indent=1)
    return payload


REASON = {
    "OK": "ok", "FAIL": "unspecified",
    "FAIL_NO_BIND": "no_bind", "FAIL_CONTRACT": "drift",
    "FAIL_DEAD_GROUP": "dead_group", "FAIL_FOREIGN_BONE": "foreign_bone",
    "FAIL_GRAFT": "graft", "FAIL_NO_METARIG": "no_metarig", "FAIL_NO_RIG": "no_rig",
    "FAIL_UNCOVERED": "orphan", "FAIL_SEMANTIC": "weight_outside_allow",
    "FAIL_BAD_RULES": "bad_rules", "SKIP_NO_DEFORM": "channel_no_deform",
    "SKIP_NO_BONE": "bone_missing",
}


def verdict_code(payload, layer):
    """把现有判词映射成 `层:原因`，仅供聚合层用，不改 payload。"""
    v = str(payload.get("verdict", "UNKNOWN"))
    if v in REASON:
        return code(layer, REASON[v])
    low = v.lower()
    for p in ("fail_", "skip_"):
        if low.startswith(p):
            return code(layer, low[len(p):] or "unknown")
    return code(layer, low or "unknown")
