# -*- coding: utf-8 -*-
"""weight_blame_pick.py — 给一条超线边挑「责任骨」：不是权重大，而是「权重差 × 该骨实际位移」最大。

    from blame_pick import pick_blame
    bone, dw, score = pick_blame(w_a, w_b, disp_mm)   # w: {骨名: 权重}, disp_mm: {骨名: 位移 mm}

为什么不能只看权重差（2026-12-09）：
  同一段脊柱上的相邻骨往往一起转，两点在这两根骨之间差 0.3 的权重，位移差也是 0——
  报出来是「spine.001 在拉」，其实是别的骨。所以用 `|Δw| × 位移` 排，位移为 0 的骨直接出局。
  关键是参照系要取**顶点实际姿态**，不是「骨头自己动多少」：裙骨完全不动，但它把半边
  顶点钉住、另半边跟腰一起走，差值全由它造成——消融实验证实（删 DEF-skirt 后 48.7 → 1.5mm）。
  全军对比都为 0（整块一起动）时才退回纯权重差，避免除零。
"""

import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))


def pick_blame(wa, wb, disp_mm):
    # 排序：set 的迭代顺序随 PYTHONHASHSEED 变，两个骨分数打平（位移同、Δw 同）时
    # 责任骨会在 A/B 之间随机翻（2026-12-11 实测：同一输入 import 三次，第三次换骨）。
    keys = sorted(set(wa) | set(wb))
    best = None
    for k in keys:
        dw = abs(float(wa.get(k, 0.0)) - float(wb.get(k, 0.0)))
        if dw < 1e-6:
            continue
        score = dw * float(disp_mm.get(k, 0.0))
        if best is None or score > best[2]:
            best = (k, round(dw, 4), round(score, 4))
    if best is not None and best[2] > 1e-9:
        return best
    # 位移全为 0：退回纯权重差
    fb = None
    for k in keys:
        dw = abs(float(wa.get(k, 0.0)) - float(wb.get(k, 0.0)))
        if fb is None or dw > fb[1]:
            fb = (k, round(dw, 4), 0.0)
    return fb if (fb and fb[1] > 1e-6) else None
