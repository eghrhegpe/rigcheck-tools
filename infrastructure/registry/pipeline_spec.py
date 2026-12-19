# -*- coding: utf-8 -*-
"""pipeline_spec.py — 出库长链步骤的单一声明。

`deliver` 的起止范围/报告文件键/执行循环、`flowcheck` 的阶段顺序都从这里取值，
避免同一套步骤在 parser、run.py、flowcheck 各枚举一份后悄悄漂移。
"""
from __future__ import annotations

# 交付链路步骤表（唯一顺序源）：`name` 与 DELIVER_CHAIN 的 role / 报告文件键一致。
DELIVER_STEP_SPECS = (
    {"name": "split", "report": "split"},
    {"name": "gate", "report": "gate"},
    {"name": "bind", "report": "bind"},
    {"name": "deform", "report": "deform"},
    {"name": "anim", "report": "anim"},
)
DELIVER_STEPS = tuple(spec["name"] for spec in DELIVER_STEP_SPECS)

# 流程完整性体检的阶段顺序（flowcheck 的 S0..S6；输出排序与漂移校验共用）。
FLOWCHECK_STAGES = ("S0/S1", "S1", "S2", "S3", "S4", "S5", "S6")
