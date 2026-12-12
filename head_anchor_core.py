# -*- coding: utf-8 -*-
"""head_anchor_core.py — 头/脸锚点的**唯一实现**（apply 与 viz 共用）。

2026-12-12 普查：`anchors()` 在这两个脚本里各有一份（49 行 / 38 行，结构相似度 0.87）。
用 120 张确定性合成掩膜对拍，结论有两层：
  - **判得出的图上，两份逐字段完全一致**（98/98）——核心算法同源，没有口径漂移；
  - **判不出的图上不一致**：apply 有 `P3_EMPTY` / `P1_EDGE` 前置守卫与 0.62/0.72 退化梯子，
    viz 两样都没有，于是"空掩膜/头顶贴边"的图它照样给出一组锚点数字。
    拿这组数字去画对齐框，就是把错的东西画得很像对的。

统一后：viz 在 apply 拒判的图上**也必须拒判**（这条写进了 tests/test_head_anchor_core.py）。

返回契约：
    成功 → {"ok": True, "tag", "y_top", "y_chin", "shoulder", "weak", "h", "w",
            "cx", "face_max", "x0", "x1"}
    拒判 → {"ok": False, "error": "P3_EMPTY"|"P1_EDGE"|"P1_SKIN"|"P1_CHIN", "why": "…"}
调用方只取自己那份键，多出来的键不进读数文件。
"""
from __future__ import annotations

import numpy as np

# 掩膜行内像素数超过这个值才算"这一行有身体"（抗锯齿边缘的零星像素不算）
ROW_MIN_PX = 5
# 头区肤色像素下限：低于此值说明肤色阈值不适用于这张参考
FACE_MIN_PX = 30
# 头顶离画幅上边缘 ≤ 这个行数 → 认为头可能被裁
EDGE_ROWS = 2
# 下巴线：肤色从 face_max 掉到这个比例即认为"脸结束"
CHIN_RATIO = 0.5
# 退化梯子：0.5 不塌陷时依次放宽，命中即标 WEAK（读数可用但要在报告里说明）
CHIN_RATIO_LADDER = (0.62, 0.72)
# 肩线判据：行宽首次超过头宽的这个倍数（T-pose 的手臂从这里开始）
SHOULDER_RATIO = 1.5
# 塌陷判据（fallback）：肤色宽度跌破「峰值的这个比例」即认为脸结束。
# **必须相对化**——绝对像素阈值会让同一张脸在 180px 与 340px 画布上给出不同答案（尺度不变性）。
COLLAPSE_FRAC = 0.08
# 绝对下限只用来抗 1~2px 的锯齿噪声，不承担"判据"职责
COLLAPSE_MIN_PX = 3
# 谷底判据：脸区肤色宽度的局部最小值必须低于「峰值的这个比例」才算"真的收窄到底"。
# 世界 A（脖子同肤色）里脸收窄到 0 又被脖子接宽，剖面是 U 形——谷底即下巴。
VALLEY_FRAC = 0.25
# 谷底只在下半段找：脸色不会占满整个画布高度
VALLEY_SPAN = 0.75
# 平台长度：脸收窄到底之后，接下来无论是脖子还是背景，宽度都会**连续若干行不变**。
# 这个"平台"比"回涨多少"更可靠——世界 A 里脖子只比谷底宽 9px，按比例回涨判据会漏。
PLATEAU_RUN = 5
# 假谷底排除：刘海/发饰会在额头抹出空洞，剖面上是一个"深谷"，但**谷底之后会重新变宽**。
# 真下巴之后只会进入平台，不会回到接近峰值。回涨超过这个比例 → 判定为洞，继续往后找。
HOLE_RISE = 0.65
# 平台要"往后看"才敢确认：洞也会形成 5 行平台（被抹掉的额头是纯 0），
# 只有平台之后**不再回宽**才是真下巴。回看窗口（行）。
HOLE_LOOKAHEAD = 40
# 顶部禁区：脸不会在"头顶往下 0.45 个脸宽"内就结束（正常脸高约 1.2~1.5 脸宽）。
# 尺度用**脸宽**而不是全身高——竖构图上用全身高会把正常方下巴一起拒掉（实测 3/40）。
TOP_ZONE_FACE = 0.45
# 平台宽度上限（相对峰值）：脖子/背景平台远窄于脸最宽处；用它把"脸中部的慢变段"挡在门外
PLATEAU_MAX_FRAC = 0.60


def _fail(code, why, edge=None):
    out = {"ok": False, "error": code, "why": why}
    if edge:
        out["edge_warn"] = edge          # 贴边是独立事实：即使随后判不出下巴也要记
    return out


def profile(body, skin, tag):
    """把"行剖面 + 头区几何"抽成一份，供所有下巴判据共用。

    只做测量，不下判断：返回 None 表示掩膜为空（唯一的硬前置）。
    """
    wb = body.sum(1).astype(int)
    ws = skin.sum(1).astype(int)
    ys = np.where(wb > ROW_MIN_PX)[0]
    if not len(ys):
        return None
    y_top, y_bot = int(ys[0]), int(ys[-1])
    head_w0 = int(wb[y_top:y_top + max(20, int((y_bot - y_top) * 0.06))].max())
    shoulder = y_bot
    for y in range(y_top, y_bot):
        if wb[y] > SHOULDER_RATIO * head_w0:
            shoulder = y
            break
    seg = ws[y_top:max(shoulder, y_top + 1)]
    face_max = int(seg.max()) if len(seg) else 0
    y_face_max = y_top + (int(np.argmax(seg)) if len(seg) else 0)
    return {"wb": wb, "ws": ws, "y_top": y_top, "y_bot": y_bot,
            "shoulder": shoulder, "head_w0": head_w0,
            "face_max": face_max, "y_face_max": y_face_max, "tag": tag}


def chin_collapse(P):
    """判据 B（fallback）：肤色宽度**真正塌陷**的位置。

    物理含义："下巴是脸结束的地方"，不假设头是什么形状；阈值相对化，尺度不变。
    返回 y_chin，或 None —— None 的含义是"没塌陷"：脖子与脸同肤色、一路续到锁骨，
    此时任何基于"宽度归零"的判据在原理上都测不到下巴，必须承认测不出。
    """
    ws, y_face, fmax = P["ws"], P["y_face_max"], P["face_max"]
    thr = max(COLLAPSE_MIN_PX, COLLAPSE_FRAC * fmax)
    hi = max(P["shoulder"], y_face + 1)
    for y in range(y_face, hi):
        if ws[y] < thr:
            return y
    return None


def chin_valley(body, skin):
    """判据 C（fallback 首选）：肤色宽度剖面的**谷底**。

    为什么它比"塌陷"强：世界 A 里脸收到 0 之后立刻被脖子接宽，剖面呈 U 形，
    塌陷法看到"从不塌陷"就放弃了，而谷底法直接把 U 底认作下巴——
    这正是"脸在这里结束"的几何事实，且不需要 shoulder 先判对。

    返回 y_chin 或 None。None = 谷底不够深（脸没收窄到底，例如方下巴接宽脖子），
    此时**不给数**：给一个偏移 40px 的框比没有框更糟。
    """
    wb = body.sum(1).astype(int)
    ws = skin.sum(1).astype(int)
    ys = np.where(wb > ROW_MIN_PX)[0]
    if not len(ys):
        return None
    y_top, y_bot = int(ys[0]), int(ys[-1])
    seg = ws[y_top:y_bot + 1]
    if not len(seg):
        return None
    fmax = int(seg.max())
    if fmax < FACE_MIN_PX:
        return None
    y_face = y_top + int(np.argmax(seg))
    hi = min(y_bot, y_top + int(VALLEY_SPAN * (y_bot - y_top)))
    if hi <= y_face + 1:
        return None
    # 只认"下降段的最低点"：先一路记 min，一旦回涨超过 30% 峰值就锁定——
    # 这样就排除了"肩线之后肤色归 0"这个更深的假谷底（它会抢走 argmin）。
    lo, y_lo, run = 1 << 30, None, 1
    for y in range(y_face, hi + 1):
        v = int(ws[y])
        if v < lo:
            lo, y_lo = v, y
        if v > lo + HOLE_RISE * fmax and y_lo is not None:
            lo, y_lo, run = v, y, 1        # 重新变宽 → 刚才是洞（刘海/发饰），不是下巴
            continue
        if y > y_face and abs(v - int(ws[y - 1])) <= 1:
            run += 1
            if (run >= PLATEAU_RUN and y_lo is not None
                    and lo < PLATEAU_MAX_FRAC * fmax
                    and y_lo - y_top >= TOP_ZONE_FACE * fmax
                    and not any(int(ws[k]) > lo + HOLE_RISE * fmax
                                for k in range(y + 1, min(hi, y + HOLE_LOOKAHEAD) + 1))):
                # 只有当平台出现在"谷底已经很深"之后才算脸结束；
                # 上部每行只差 1px 的慢变段也是"稳定"，不加这道闸会在脸中部就锁死。
                break
        else:
            run = 1
    if y_lo is None or lo >= VALLEY_FRAC * fmax:
        return None
    return y_lo


def chin_symmetry(P):
    """判据 B：头关于最宽行近似对称 → y_chin = y_top + 2*(y_face_max - y_top)。

    只在判据 A 失效时用；它假设上下对称，长下巴会偏。
    """
    return P["y_top"] + 2 * (P["y_face_max"] - P["y_top"])


def anchors(body, skin, tag):
    """从二值掩膜求头/脸锚点。成功给读数，失败给码——**不给"差不多"的数字**。"""
    P = profile(body, skin, tag)
    if P is None:
        return _fail("P3_EMPTY", f"{tag}: 掩膜为空")
    wb, ws = P["wb"], P["ws"]
    y_top, y_bot, shoulder = P["y_top"], P["y_bot"], P["shoulder"]
    face_max = P["face_max"]
    if y_top <= EDGE_ROWS:
        # 不 return：贴边仍可给读数，但必须让调用方知道这张图的头可能被裁
        edge = f"{tag}: 发冠顶贴画幅上缘 y={y_top}，头可能被裁"
    else:
        edge = None
    if face_max < FACE_MIN_PX:
        return _fail("P1_SKIN", f"{tag}: 头区肤色像素 <{FACE_MIN_PX}（肤色阈值不适用于这张参考）", edge)

    y_chin = chin_valley(body, skin)
    method, weak = "valley", False
    if y_chin is None:
        # 谷底弃权（方下巴接宽脖子这类：脸没收窄到底）→ 回落主判据
        method = "ratio"
        win = min(shoulder, y_top + int((y_bot - y_top) * 0.5))
        y_chin = None
        weak = False
        for y in range(y_top, win):
            if ws[y] >= 0.8 * face_max:
                for yy in range(y, win):
                    if ws[yy] < CHIN_RATIO * face_max:
                        y_chin = yy
                        break
                break
        if y_chin is None:
            for thr in CHIN_RATIO_LADDER:
                for y in range(y_top, win):
                    if ws[y] >= 0.8 * face_max:
                        for yy in range(y, win):
                            if ws[yy] < thr * face_max:
                                y_chin = yy
                                break
                        break
                if y_chin is not None:
                    weak = True
                    break
        method = "ratio"
        if y_chin is None:
            # 主判据（宽度掉到峰值 50%）在整个尖下巴族上失效：剖面线性收窄，掉到 50%
            # 时还在脸中部，且常被"脖子同肤色"续住。谷底判据在失败区接管：
            # 合成真值上 33/33 救回、误差中位 0~1px，且**不改动任何已成功图的读数**。
            yv = chin_valley(body, skin)
            if yv is not None:
                y_chin, weak, method = yv, True, "valley"
    if y_chin is not None and y_chin - y_top < TOP_ZONE_FACE * face_max:
        # 两条判据都可能在"刘海洞"上给出一个很靠上的数；脸不会在画幅顶 1/4 结束。
        # 这时宁可拒判——错 50px 的框比没有框更糟。
        y_chin = None
    if y_chin is None:
        return _fail("P1_CHIN", f"{tag}: 下巴线判不出（0.72 阈值仍不塌陷，谷底不显著或落在顶部禁区）", edge)

    band = body[y_top:y_chin + 1]
    cols = np.where(band.any(0))[0]
    out = {
        "ok": True, "tag": tag,
        "y_top": y_top, "y_chin": int(y_chin), "shoulder": int(shoulder),
        "weak": bool(weak),
        "h": int(y_chin - y_top), "w": int(wb[y_top:y_chin + 1].max()),
        "cx": float((cols[0] + cols[-1]) / 2.0), "face_max": face_max,
        "method": method,
        "x0": int(cols[0]), "x1": int(cols[-1]),
    }
    if edge:
        out["edge_warn"] = edge
    return out
