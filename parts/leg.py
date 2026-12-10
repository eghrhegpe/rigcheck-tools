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
            out += [("DEF-thigh." + s, (0.01, y, r.z_hip - 0.05 * r.H), (0.01, y, r.z_hip - 0.23 * r.H), "DEF-pelvis"),
                    ("DEF-shin." + s, (0.01, y, r.z_hip - 0.23 * r.H), (0.01, y, r.z_hip - 0.40 * r.H), "DEF-thigh." + s),
                    ("DEF-foot." + s, (0.01, y, r.z_hip - 0.40 * r.H), (0.10, y, r.z0 + 0.02 * r.H), "DEF-shin." + s)]
        return out

    def claim(self, ctx, taken):
        r = ctx["ref"]
        zmax = r.z_hip + 0.02 * r.H
        out = {}
        for i in range(ctx["n"]):
            p = ctx["co"][i]
            if i in taken or p.z > zmax:
                continue
            dl, dr = r.dleg(p)
            if min(dl, dr) < 1.0 * r.r_leg(p.z):
                out[i] = "leg" + ("L" if dl <= dr else "R")
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        s = sub[-1]
        z = ctx["co"][i].z
        R = ctx["ramp"]
        hip = r.z_hip
        if z > hip - 0.05 * r.H:
            k = R(z, hip + 0.02 * r.H, hip - 0.05 * r.H)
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
