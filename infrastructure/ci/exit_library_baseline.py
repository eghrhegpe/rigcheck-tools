# -*- coding: utf-8 -*-
"""规则 32 冻结清单：被 import 的模块里 sys.exit / input（2026-12-12 首建）。

脚本自己 sys.exit(2) 是用法契约，正当；被 import 成库之后同一条语句会杀掉调用方进程，
或让无人值守管线卡在 input()。冻结只减不增；修法是抛异常（SystemExit 由入口统一转码）。
"""
from __future__ import annotations

FROZEN = {
    'tools/viewer/cdp_harness.py': 7,
    'new_asset.py': 3,
    'rig_build_tpose.py': 2,
}
