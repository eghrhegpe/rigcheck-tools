# -*- coding: utf-8 -*-
"""扫掠读数的聚合与判词（唯一实现）。

一段扫掠跑完会得到一堆行：每行一件 × 一个角度，带 `p999`（条 0.999 分位拉伸比）、
`ratio`（单边最大比值）、`spike_rate`（尖刺边占比）、`class`（件分类）。

三档判词的坑都在这三条规则里，全部是"验证通过但东西已经坏"换来的（逐条见行内注释）：

1. **取最坏行按 `p999`，不按 `ratio`**：一条退化边能把某行 ratio 顶到 9× 而 p99.9 仍是 1.0，
   于是判词读到 1.0 判 OK。
2. **尖刺看该类全部行的最大值**，不看"p99.9 最坏的那一行"：否则 A 件 p99.9 高但尖刺 0、
   B 件 p99.9 一般但尖刺 2% 时，B 永远选不中，尖刺这道判据形同虚设。
3. **按类分开判**（skin / hair / cloth 各自的上限），不合并成单一布尔。

住在这里的理由与 `core/partclass` 相同：纯 dict/float 运算，却被 `import bpy` 的
`pose_sweep` 挡在 CI 门外。
"""
from __future__ import annotations

CLASS_ORDER = ("skin", "hair", "cloth")


def worst_rows(rows, key="ratio", k=5, klass_filter=None):
    """按读数取最坏的 k 行（同分时按件名稳定排序）。"""
    pool = [r for r in rows if klass_filter is None or r["class"] == klass_filter]
    return sorted(pool, key=lambda r: (-r[key], r["part"]))[:k]


def spike_max(rows, klass):
    """该类别里**全部行**的最高尖刺占比。"""
    v = 0.0
    for r in rows:
        if r["class"] != klass:
            continue
        v = max(v, float(r.get("spike_rate", 0.0) or 0.0))
    return v


def verdict(rows, limits, spike_limits=None):
    """三档取最坏，返回 `(worst dict, 判词)`；`spike_limits` 可选 `{class: 上限占比}`。"""
    worst = {}
    for c in CLASS_ORDER:
        top = worst_rows(rows, key="p999", k=1, klass_filter=c)
        worst[c] = top[0] if top else None
    sp_lim = spike_limits or {}
    bad = [c for c in CLASS_ORDER
           if worst[c] and (worst[c]["p999"] > limits[c]
                            or (c in sp_lim and spike_max(rows, c) > sp_lim[c]))]
    return worst, ("FAIL " + "+".join(b.upper() for b in bad) if bad else "OK")
