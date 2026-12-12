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


def _fail(code, why, edge=None):
    out = {"ok": False, "error": code, "why": why}
    if edge:
        out["edge_warn"] = edge          # 贴边是独立事实：即使随后判不出下巴也要记
    return out


def anchors(body, skin, tag):
    """从二值掩膜求头/脸锚点。成功给读数，失败给码——**不给"差不多"的数字**。"""
    wb = body.sum(1).astype(int)
    ys = np.where(wb > ROW_MIN_PX)[0]
    if not len(ys):
        return _fail("P3_EMPTY", f"{tag}: 掩膜为空")
    y_top, y_bot = int(ys[0]), int(ys[-1])
    if y_top <= EDGE_ROWS:
        # 不 return：贴边仍可给读数，但必须让调用方知道这张图的头可能被裁
        edge = f"{tag}: 发冠顶贴画幅上缘 y={y_top}，头可能被裁"
    else:
        edge = None
    head_w0 = int(wb[y_top:y_top + max(20, int((y_bot - y_top) * 0.06))].max())
    shoulder = y_bot
    for y in range(y_top, y_bot):
        if wb[y] > SHOULDER_RATIO * head_w0:
            shoulder = y
            break

    ws = skin.sum(1).astype(int)
    if ws[y_top:shoulder].max() < FACE_MIN_PX:
        return _fail("P1_SKIN", f"{tag}: 头区肤色像素 <{FACE_MIN_PX}（肤色阈值不适用于这张参考）", edge)
    face_max = int(ws[y_top:shoulder].max())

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
    if y_chin is None:
        return _fail("P1_CHIN", f"{tag}: 下巴线判不出（0.72 阈值仍不塌陷，肤色可能一路吃到脖子/衣服）", edge)

    band = body[y_top:y_chin + 1]
    cols = np.where(band.any(0))[0]
    out = {
        "ok": True, "tag": tag,
        "y_top": y_top, "y_chin": int(y_chin), "shoulder": int(shoulder),
        "weak": bool(weak),
        "h": int(y_chin - y_top), "w": int(wb[y_top:y_chin + 1].max()),
        "cx": float((cols[0] + cols[-1]) / 2.0), "face_max": face_max,
        "x0": int(cols[0]), "x1": int(cols[-1]),
    }
    if edge:
        out["edge_warn"] = edge
    return out
