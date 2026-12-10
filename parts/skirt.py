from .base import Part


class Skirt(Part):
    """裙：不再要求「独立岛」（丛雨的和服裙与躯干同岛），改成场判据
    —— 落在 [裙摆, 腰+] 高度带、离体轴足够远（>2.6×r_shin）、且不在腿管里。"""
    name = "skirt"

    def bones(self, ctx):
        r = ctx["ref"]
        return [("DEF-skirt", (0, 0, r.z_hip + 0.16 * r.H), (0, 0, r.z_hem), "DEF-pelvis")]

    def claim(self, ctx, taken):
        r = ctx["ref"]
        lo = r.z_hem - 0.01 * r.H
        hi = r.z_hip + 0.16 * r.H
        rout = 1.25 * r.waist_r
        out = {}
        for i in range(ctx["n"]):
            if i in taken:
                continue
            p = ctx["co"][i]
            if not (lo <= p.z <= hi):
                continue
            import math
            if math.hypot(p.x - r.cx, p.y - r.cy) < rout:
                continue
            out[i] = "skirt"
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p = ctx["co"][i]
        # 裙摆上缘给一点 pelvis 渐变，避免腰线硬折
        k = ctx["ramp"](p.z, r.z_hip + 0.16 * r.H, r.z_hip)
        W("DEF-skirt", i, 1.0)
        if k > 0:
            W("DEF-pelvis", i, 0.25 * k)
            W("DEF-skirt", i, 1.0 - 0.25 * k)

    def allowed(self, ctx):
        return {"DEF-skirt", "DEF-pelvis"}
