import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import math

from .base import Part


class Leg(Part):
    """腿：半径用 r_shin 缩放（1.0→1.45 随高度），高度上限由 z_hip 定，不再用 0.11/0.47 硬值。"""
    name = "leg"

    def bones(self, ctx):
        r = ctx["ref"]
        out = []
        for s, sg in (("L", 1), ("R", -1)):
            y = r.yL if s == "L" else r.yR
            # 股骨头上提到髋褶线（z_hip−0.02H=0.45）：原来在 −0.05H=0.42，比大腿顶面/盆底(0.455)低 33mm，
            # 屈髋时转轴在肉里、可见的大腿顶面却半锚在骨盆上 → 出现一道横台阶、膝盖看着往下沉（§11.46 实测）
            out += [("DEF-thigh." + s, (0.01, y, r.z_hip - 0.02 * r.H), (0.01, y, r.z_hip - 0.23 * r.H), "DEF-pelvis"),
                    ("DEF-shin." + s, (0.01, y, r.z_hip - 0.23 * r.H), (0.01, y, r.z_hip - 0.40 * r.H), "DEF-thigh." + s),
                    ("DEF-foot." + s, (0.01, y, r.z_hip - 0.40 * r.H), (0.10, y, r.z0 + 0.02 * r.H), "DEF-shin." + s)]
        return out

    def claim(self, ctx, taken):
        r = ctx["ref"]
        zmax = r.z_hip + 0.02 * r.H
        # 膝下（z < 髋 −0.20H）是硬属腿区：靴筒/靴内衬曾被 core 认成 pelvis，
        # 抬腿时脚在动、这 305 个点原地不动，靴子被拉成扇片（2026-12-10 实测）。
        low_z = r.z_hip - 0.20 * r.H
        out = {}
        for i in range(ctx["n"]):
            p = ctx["co"][i]
            if p.z > zmax:
                continue
            low = p.z < low_z
            sole = p.z < (getattr(r, "z0", 0.0) + 0.03 * r.H)   # 触地片：只可能属脚
            if i in taken and not low and not sole:
                continue
            dl, dr = r.dleg(p)
            if sole or min(dl, dr) < (1.35 if low else 1.0) * r.r_leg(p.z):
                out[i] = "leg" + ("L" if dl <= dr else "R")
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        s = sub[-1]
        z = ctx["co"][i].z
        R = ctx["ramp"]
        hip = r.z_hip
        if z > hip - 0.022 * r.H:
            # 过渡带收在髋褶两侧各 1cm：褶上归骨盆（臀部曲线不动），褶下归腿。
            # 旧带宽 7cm 且最低点比转轴还低，等于让褶子以下的肉跟着骨盆走 → 台阶
            k = R(z, hip - 0.002 * r.H, hip - 0.022 * r.H)
            W("DEF-thigh." + s, i, k)
            W("DEF-pelvis", i, 1 - k)
        elif z > hip - 0.21 * r.H:
            W("DEF-thigh." + s, i, 1.0)
        elif z > hip - 0.25 * r.H:
            k = R(z, hip - 0.21 * r.H, hip - 0.25 * r.H)
            W("DEF-thigh." + s, i, k)
            W("DEF-shin." + s, i, 1 - k)
        elif z > hip - 0.38 * r.H:
            W("DEF-shin." + s, i, 1.0)
        elif z > hip - 0.405 * r.H:
            k = R(z, hip - 0.38 * r.H, hip - 0.405 * r.H)
            W("DEF-shin." + s, i, k)
            W("DEF-foot." + s, i, 1 - k)
        else:
            W("DEF-foot." + s, i, 1.0)

    def allowed(self, ctx):
        a = {"DEF-pelvis"}
        for s in "LR":
            a |= {"DEF-thigh." + s, "DEF-shin." + s, "DEF-foot." + s}
        return a
