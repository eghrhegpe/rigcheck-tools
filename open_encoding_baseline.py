# -*- coding: utf-8 -*-
"""规则 30 冻结清单：文本 open 无 encoding（2026-12-12 首建 69 处 / 54 文件，当日清零）。

**当日清零**：69 → 0（AST 批改，只给文本模式补 `encoding="utf-8"`，二进制模式不动）。
FROZEN 留空当回归哨兵：下次谁再 `open(p)` 一行，读数从「新增 0 / 存量 0」变「新增 1」。

为什么算缺陷：不带 encoding 的文本 open 走 locale 默认——Linux 上通常 UTF-8 侥幸能跑，
Windows 默认 GBK 读 UTF-8 读数直接 UnicodeDecodeError；这类错只在换机器时才现形。
"""
from __future__ import annotations

FROZEN = {}
