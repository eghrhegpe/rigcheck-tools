"""pose_strain_pick.py — strain_pick：从顶点 x 坐标定「这一侧在哪边」。

为什么要单独抽成纯函数：各件左右符号不一致（同一件里 L 可能 x<0 也可能 x>0），
硬编码 --xsign 会让「切右腿」实际切到左腿，而且不报错、只是效果为零。抽出来后可以
在没有 bpy 的环境里直接测，防止再退回到硬编码。
"""

import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


def pick_xsign(xs, foot_idx):
    """按脚骨顶点 x 的多数票定符号；平票或空集退化成均值符号，仍无法判定则报 None。

    参数：xs 每个顶点世界 x（mm 或 m 均可，只看符号）；foot_idx 本侧脚骨权重>0.5 的顶点下标。
    返回：{"xsign": +1/-1/None, "n": 顶点数, "pos": x>0 个数, "neg": x<0 个数, "mean": 均值}
    """
    idx = list(foot_idx)
    n = len(idx)
    pos = sum(1 for i in idx if xs[i] > 0)
    neg = sum(1 for i in idx if xs[i] < 0)
    mean = (sum(float(xs[i]) for i in idx) / n) if n else 0.0
    if pos > neg:
        s = 1.0
    elif neg > pos:
        s = -1.0
    elif n:
        s = 1.0 if mean > 0 else (-1.0 if mean < 0 else None)
    else:
        s = None
    return {"xsign": s, "n": n, "pos": pos, "neg": neg, "mean": mean}
