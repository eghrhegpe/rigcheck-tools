import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from .base import Part


class Hair(Part):
    """发：岛判据保留（发在两种资产上都是独立岛），但阈值全部换成 ref 归一量。"""
    name = "hair"

    def bones(self, ctx):
        r = ctx["ref"]
        hd = r.z_hip + 0.32 * r.H
        return [("DEF-hair", (0.03 * r.y_arm_max / 0.42, 0, r.z1 - 0.14 * r.H),
                 (-0.06 * r.y_arm_max / 0.42, 0, hd + 0.15 * r.H), "DEF-head"),
                ("DEF-hair.L", (0.02, 0.17 * r.y_arm_max, r.z1 - 0.16 * r.H),
                 (0.02, 0.24 * r.y_arm_max, hd + 0.12 * r.H), "DEF-head"),
                ("DEF-hair.R", (0.02, -0.17 * r.y_arm_max, r.z1 - 0.16 * r.H),
                 (0.02, -0.24 * r.y_arm_max, hd + 0.12 * r.H), "DEF-head")]

    def claim(self, ctx, taken):
        r = ctx["ref"]
        top = r.z1 - 0.22 * r.H
        hang = r.z_hip + 0.16 * r.H
        ay_max = 0.40 * r.y_arm_max
        rm_max = 0.45 * r.y_arm_max
        out = {}
        for it in ctx["isl"]:
            if it["z1"] > top and it["z0"] < hang and it["ay"] < ay_max and it["rm"] < rm_max and it["n"] >= 200:
                for i in it["vs"]:
                    if i not in taken and i not in out:
                        out[i] = "hair"
        for i in range(ctx["n"]):
            if i in taken or i in out:
                continue
            if ctx["co"][i].z > r.z1 - 0.12 * r.H:
                out[i] = "hair"
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p = ctx["co"][i]
        z = p.z
        s = "L" if p.y >= 0 else "R"
        ztop = r.z1 - 0.14 * r.H
        zbot = r.z_hip + 0.15 * r.H
        if z > ztop:
            W("DEF-hair", i, 1.0)
        else:
            k = ctx["ramp"](z, ztop, zbot)
            W("DEF-hair", i, 1 - k)
            W("DEF-hair." + s, i, k)

    def allowed(self, ctx):
        return {"DEF-hair", "DEF-hair.L", "DEF-hair.R"}
