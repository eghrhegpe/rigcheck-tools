# -*- coding: utf-8 -*-
"""ratchet.py — 按文件计数冻结的通用只减不增（ratchet）对账。

行业里 lint / type-check 的存量治理通常用同一套形状：基线按文件记额度，新代码只在
超出额度时报错；实际值降下来时提示收紧基线。此前 open-ww / json-atomic / except-pass /
open-encoding / mixed-return / exit-in-library 各自抄了一份核对循环，口径容易分叉。
这里收成唯一实现，规则函数只负责产出 (文件, 行号, 说明) 命中元组。
"""
from __future__ import annotations


def apply_ratchet(hits, frozen, *, raw=False, suffix=None, message=None):
    """把命中列表按 frozen 的按文件额度做 ratchet 对账，返回统一结果字典。

    Args:
        hits: [(rel_path, lineno, why), ...]，同一文件内允许任意顺序。
        frozen: {rel_path: 允许存量条数}，缺省为 0。
        raw: True 时忽略额度，把所有命中都放进 new（增量/预览用）。
        suffix: 追加到每条 why 后的模板（支持 {allow}）。
        message: 覆盖 why 的固定模板（支持 {allow}）；与 suffix 二选一。
    Returns:
        {"new", "debt", "shrunk", "files", "frozen"}，字段与历史规则输出保持兼容。
    """
    per_file = {}
    for rel, ln, why in hits:
        per_file.setdefault(rel, []).append((ln, why))

    new = []
    for rel, items in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(items) if raw else sorted(items)[allow:]
        for ln, why in picked:
            if message is not None:
                text = message.format(allow=allow)
            elif suffix is not None:
                text = why + suffix.format(allow=allow)
            else:
                text = why
            new.append((rel, ln, text))

    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}
