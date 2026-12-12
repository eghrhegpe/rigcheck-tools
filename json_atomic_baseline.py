# -*- coding: utf-8 -*-
"""规则 27 的冻结清单：`json.dump(obj, open(p,\"w\"))`（2026-12-12 首建 122 处 / 105 文件）。

**2026-12-12 当日清零**：122 → 0（本会话改 7 处关键读数/合同，另一会话批量改 104 文件剩余部分，
本会话再收 27 处）。FROZEN 留空——空表也要保留，它是回归哨兵：下次谁再手搓一行，
`toollint/json-atomic：新增 1 / 存量 0` 会当场变红，不需要重新建表。

改法：`rigcheck_util.write_json(path, obj, indent=N)`（默认 atomic=True：tmp + uuid + fsync + rename）。
"""
from __future__ import annotations

FROZEN = {}
