"""rigcheck_util.py — 纯 Python 侧的共用小工具（不 import bpy，任何脚本都能用）。

为什么存在：`run.py` 与 `status_scan.py` 各有一份 `_pad()`，注释写着「反向 import 会成环，
故复制」。复制就是两处会漂移的口径——抽到这里，两边 import 同一份。
"""
from __future__ import annotations


def pad(s: str, width: int) -> str:
    """按显示宽度补空格：中文算 2 列，否则表格会歪。"""
    w = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, width - w)