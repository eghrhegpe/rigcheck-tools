# -*- coding: utf-8 -*-
"""tools/gate/verdicts.py — 把 83 个自由判词收敛到 5 类，但不逼所有人改输出。

为什么只做"归一化"不做"重写"：
    全仓 `verdict` 键 599 处、83 个 label 各文件自定，直接改成枚举是一次大爆炸式重构。
    先加一层只读映射：老输出一个字节不动，新报表按 5 类聚合。前缀驱动的规则让
    `EYEDIAG_FAIL`、`SPLIT_FAIL_AGAIN` 这种新词自动归类，不必回头改表——否则
    词表本身会变成新的门（正是 2026-12-12 对照里说的"自由判词不可聚合"的解药）。

5 类 + 退出码：
    PASS 0 / WARN 0（出数但带限） / FAIL 1 / ERROR 1（fail-closed） / SKIP 2
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

CLASSES = ("PASS", "WARN", "FAIL", "ERROR", "SKIP")
EXIT = {"PASS": 0, "WARN": 0, "FAIL": 1, "ERROR": 1, "SKIP": 2}

# 精确覆盖：语义与字面不一致的那些，别让前缀规则猜错
EXPLICIT = {
    # —— 通过（含"通过但带说明"的变体，语义上不拦）——
    "PASS_WITH_LIMITS": "WARN", "PARTIAL": "WARN", "MONOLITH": "WARN",
    "SPLIT_PASS": "PASS", "SPLIT_OK": "PASS", "EYEDIAG_OK": "PASS",
    "PRIORITY_OK": "PASS", "IKFK_OK": "PASS", "RIG_OK": "PASS",
    "PRIORITY_FAIL": "FAIL", "PRIORITY_UNTESTED": "SKIP",
    "RIG_CONSISTENT": "PASS", "LINK_OK": "PASS", "FIT": "PASS",
    "CLEAN": "PASS", "COMPARABLE": "PASS",
    # —— 可疑/待复核：出数但不判死 ——
    "RIG_SUSPECT": "WARN", "RIG_MINOR": "WARN", "RIG_AMBIGUOUS": "WARN",
    "SUSPECT": "WARN", "REVIEW": "WARN", "TEAR_RISK": "WARN",
    "PRIORITY_NEEDS_SPLIT": "WARN", "BIND_RISK": "WARN",
    # —— 明确失败（几何/绑定/权重/渲染/动检）——
    "BAD": "FAIL", "BARE": "FAIL", "RIG_CONTAMINATED": "FAIL",
    "REJECT_CHAIN": "FAIL", "PRIORITY_BLOCKED": "FAIL", "AXIS_MISMATCH": "FAIL",
    "NO_BIND": "FAIL", "NOBONE": "FAIL", "RIG_MISSING": "FAIL",
    "NO_GEOM": "FAIL", "NO_IMAGE": "FAIL", "LINK_DEAD": "FAIL",
    "INVALID_FRAME": "FAIL", "NO_SUBJECT": "FAIL", "GROUP_MIXED_SOURCE": "FAIL",
    "LIMB_STATIC": "FAIL", "BOTH_DEAD": "FAIL", "FK_MODE_DEAD": "FAIL",
    "IK_MODE_DEAD": "FAIL", "ANIM_POLLUTED": "FAIL", "DEFORM_FAIL_KNOWN": "FAIL",
    # —— 动作片判据（criteria/anim_clip.json 的 verdict）——
    "FROZEN": "FAIL", "WRONG_PHASE": "FAIL", "KNEE_BEHIND": "FAIL",
    "FOOT_SLIP": "FAIL", "FLOAT": "FAIL", "JERK": "FAIL", "GATE": "FAIL",
    # —— 未判/不适用（不给 0 分，也不拦）——
    "UNTESTED": "SKIP", "NO_JUDGE": "SKIP", "NO_DATA": "SKIP",
    "UNDECIDED": "SKIP", "UNKNOWN": "SKIP", "RETIRE": "SKIP",
    "TOO_BIG": "SKIP", "NO_ARM": "SKIP", "NO_UV": "SKIP",
    "REPORT": "SKIP", "REPORT_NO_FRAME_CHECK": "SKIP",
    # —— 拉伸退化判据（ADR-013 五态；比值/绝对双门 + 口径不可比）——
    "REGRESSION": "FAIL",                 # 绝对+比值同时恶化且扩散佐证成立
    "NO_CONFIRMED_REGRESSION": "PASS",    # 未确认回退（含 absolute_only 单维恶化）
    "MEASUREMENT_SENSITIVE": "WARN",      # 比值恶化、绝对未恶化——尺子换了不是东西坏了
    "INCOMPARABLE": "ERROR",              # 口径不同（rest/边集/采样/统计任一）→ 不许判 PASS
    "LEGACY_READONLY": "SKIP",            # v1 历史读数只读复现旧口径，不参与新判词
    # —— 证据不足：跑没跑成 ≠ 通过（BindingGate v1 四态的第四态）——
    # 语义是「数据不够 / 报告缺字段 / 工具没跑」，绝不能并进 PASS，也不能当 SKIP
    # （SKIP = 该工况不适用，这里恰恰是适用但没证成），故与 INCOMPARABLE 同归 fail-closed。
    "UNVERIFIED": "ERROR", "NO_EVIDENCE": "ERROR",
    # —— 只测量不下判决（orient_audit / orient_components 恒 MEASURED_ONLY，不接门禁）——
    "MEASURED_ONLY": "SKIP",
    # —— 目标源码解析不了（reports 探针：分析器读不进输入 → 未验证，fail-closed）——
    "SYNTAX": "ERROR",
    # —— 工具拒绝执行（fail-closed）——
    "GUARD_BLOCKED": "ERROR", "REFUSED": "ERROR",
    # —— 拆件闸按用途分档（rev4）：fixed_outfit 档不要求拆件形态，绑定/形变绿即放行；
    # 与 status_scan 的 PASS_TIER_NA 同口径归 PASS（不是「拆件合格」，也不是没判）——
    "SPLIT_NA_TIER": "PASS",
    # —— 骨链零样本（chain_gap）：适用但没筛出任何肢体长件 → 数据不够，不能并进 PASS，
    # 与 UNVERIFIED 同归 fail-closed（脚本自身也退 2，不给 0）——
    "NO_EVIDENCE": "ERROR",
    # —— viewer 面映射安全位：SAFE = 口径一致可放行；REJECT = 映射不可信，必须拦 ——
    "SAFE": "PASS",
    "REJECT": "FAIL",
    # —— 源 UV 三档闸门（uv_gate_tier.source_gate）：分流动作词而非质量判词 ——
    "DIRECT": "PASS",   # 源可直接复用
    "REPAIR": "WARN",   # 需修复/谨慎（BLOCK 已由前缀映射为 ERROR）
}

# 顺序有意义：先长前缀，再短前缀
PREFIX = (
    ("SPLIT_FAIL", "FAIL"),
    ("PASS", "PASS"),
    ("OK", "PASS"),
    ("WARN", "WARN"),
    ("FAIL", "FAIL"),
    ("BAD", "FAIL"),
    ("ERROR", "ERROR"),
    ("BLOCK", "ERROR"),
    ("SKIP", "SKIP"),
    ("NA", "SKIP"),
)


SUFFIX = (
    ("_FAIL", "FAIL"), ("_PASS", "PASS"), ("_OK", "PASS"),
    ("_WARN", "WARN"), ("_ERROR", "ERROR"), ("_SKIP", "SKIP"),
)


def normalize(label: str) -> str:
    if not label:
        return "UNKNOWN"
    key = str(label).strip().upper()
    if key in EXPLICIT:
        return EXPLICIT[key]
    for pre, cls in PREFIX:
        if key.startswith(pre):
            return cls
    for suf, cls in SUFFIX:          # EYEDIAG_FAIL / SPLIT_WARN 这类后置词
        if key.endswith(suf):
            return cls
    return "UNKNOWN"


def exit_code(label: str) -> int:
    cls = normalize(label)
    return EXIT.get(cls, 1)          # 未知 = fail-closed，不给 0


def aggregate(counts: dict) -> dict:
    """{label: n} → {class: n}，缺的类补 0，便于报表对齐列。"""
    out = {c: 0 for c in CLASSES}
    for label, n in counts.items():
        out[normalize(label)] += int(n)
    return out
