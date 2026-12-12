# -*- coding: utf-8 -*-
"""head_synth.py — 头/脸锚点的**带真值**合成数据。

为什么需要它：2026-12-12 之前的对拍只回答"两份实现是否一致"，没回答"算得准不准"。
一致性高的两份实现可以一起错。要有真值才能量绝对误差，所以这里用参数化几何造图，
每张图都带 `y_chin_true / cx_true / shoulder_true`。

几何模型（三层）：
  头  = 椭圆，中心 (cx, cy)，半轴 (a, b) —— 肤色
  脖  = 竖直条，宽 neck_w，从下巴 y 到肩 —— **也涂肤色**（这是真实渲染最常见的坑：
        肤色剖面一路吃到锁骨，靠"掉到 50%"找下巴会永远不塌陷）
  肩  = 梯形，从 shoulder_y 起宽到画幅 —— 非肤色

两个世界：
  WORLD_A  脖子是肤色  → 下巴只能靠"宽度骤降"的几何信号，不能靠肤色
  WORLD_B  脖子不是肤色 → 肤色剖面在下巴处直接断崖，问题简单

特殊变体：empty（空掩膜）、edge（头顶贴画幅上缘）、noskin（肤色全 0）、blur（抗锯齿抖动）。
"""
from __future__ import annotations

import numpy as np


def _smooth(m, k=3):
    """k×k 均值平滑后二值化 —— 模拟抗锯齿边缘，让行像素数出现 ±2 的抖动。"""
    f = np.ones((k, k), dtype=float) / (k * k)
    pad = k // 2
    p = np.pad(m.astype(float), pad, mode="edge")
    out = np.zeros_like(m, dtype=float)
    for dy in range(k):
        for dx in range(k):
            out += f[dy, dx] * p[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return out


def make_case(i, seed=20261212):
    """返回 dict：body/skin(bool 掩膜)、truth(真值)、meta(标签)。确定性：同 i 同图。"""
    rng = np.random.default_rng(seed + i)

    world = "A" if i % 2 == 0 else "B"
    variant = "plain"
    if i % 17 == 16:
        variant = "empty"
    elif i % 13 == 12:
        variant = "edge"
    elif i % 11 == 10:
        variant = "noskin"
    elif i % 7 == 6:
        variant = "blur"

    W = int(rng.integers(180, 340))
    H = int(rng.integers(280, 440))
    body = np.zeros((H, W), bool)
    skin = np.zeros((H, W), bool)

    if variant == "empty":
        return {"body": body, "skin": skin,
                "truth": None, "meta": {"i": i, "world": world, "variant": variant,
                                        "family": "ellipse",
                                        "expect": "P3_EMPTY"}}

    a = W * rng.uniform(0.105, 0.155)          # 头半宽
    b = a * rng.uniform(1.18, 1.42)            # 头半高
    # 头型族：这是"尺子自证"的关键——只在椭圆上赢不算赢
    # 族与 world 必须正交：world=i%2，族=(i//2)%4。用 i%4 会让"族"和"世界"混杂，
    # 四族各只落在一个世界里 —— 那样量出来的差异分不清是头型还是肤色造成的。
    family = ("ellipse", "square", "point", "long")[(i // 2) % 4]
    P = {"ellipse": 2.0, "square": 6.0, "point": 1.3, "long": 2.0}[family]
    # long = 上下不对称（下半拉长 30%）：专门用来打"头关于中线对称"这个假设
    b_dn = b * (1.30 if family == "long" else 1.0)
    cx = W * rng.uniform(0.46, 0.54)
    if variant == "edge":
        y_top = 0.0                            # 头顶顶到画幅上缘
    else:
        y_top = H * rng.uniform(0.05, 0.13)
    cy = y_top + b
    y_chin_true = cy + b_dn

    neck_ratio = rng.uniform(0.38, 0.55)
    shoulder_y = min(y_chin_true + b * rng.uniform(0.45, 0.75), H - 1)
    shoulder_half = W * rng.uniform(0.40, 0.48)

    yy, xx = np.mgrid[0:H, 0:W]
    # 超椭圆：p=2 椭圆 / p=6 方下巴 / p=1.3 尖下巴；下半用 b_dn（long 族不对称）
    bb = np.where(yy <= cy, b, b_dn)
    head = np.abs((xx - cx) / a) ** P + np.abs((yy - cy) / bb) ** P <= 1.0
    if variant == "edge":
        head &= yy >= 0

    neck_w = a * neck_ratio
    neck = (np.abs(xx - cx) <= neck_w) & (yy >= y_chin_true) & (yy <= shoulder_y)

    # 肩：梯形，肩线处宽 = 头宽 * 1.9，往下逐行加宽
    sh = yy >= shoulder_y
    grow = 0.55 * np.clip(yy - shoulder_y, 0, None)
    shoulder = sh & (np.abs(xx - cx) <= shoulder_half + grow)
    shoulder_w = np.abs(xx - cx) <= shoulder_half + grow
    del shoulder_w

    body |= head | neck | shoulder
    skin |= head
    if world == "A":
        skin |= neck                            # 脖子也是肤色 —— 真正难的那个世界
    if variant == "noskin":
        skin &= False

    if variant == "blur":
        body = _smooth(body.astype(float)) >= 0.5
        skin = _smooth(skin.astype(float)) >= 0.5

    truth = {"y_top": int(round(cy - b)), "y_chin": int(round(y_chin_true)),
             "family": family, "b": float(b),
             "cx": float(cx), "shoulder": int(round(shoulder_y)),
             "h": int(round(b + b_dn)), "w": int(round(2 * a)), "b_dn": float(b_dn)}
    if variant == "edge":
        truth["y_top"] = 0
    return {"body": body, "skin": skin, "truth": truth,
            "meta": {"i": i, "world": world, "variant": variant,
                     "family": family, "expect": None}}
