from .base import Part


class Arm(Part):
    """臂：横向阈值按 y_arm_max 归一（丛雨 0.39 / 茉子 0.42），竖向按 z_hip 偏移。"""
    name = "arm"

    def _y(self, ctx, k):
        return k * ctx["ref"].y_arm_max

    def bones(self, ctx):
        r = ctx["ref"]
        z = r.z_hip + 0.30 * r.H
        out = []
        for s, sg in (("L", 1), ("R", -1)):
            ys = [self._y(ctx, k) * sg for k in (0.07, 0.25, 0.67, 0.845, 1.0)]
            out += [("DEF-shoulder." + s, (0, ys[0], z), (0, ys[1], z), "DEF-chest"),
                    ("DEF-upper_arm." + s, (0, ys[1], z), (0, ys[2], z), "DEF-shoulder." + s),
                    ("DEF-forearm." + s, (0, ys[2], z), (0, ys[3], z), "DEF-upper_arm." + s),
                    ("DEF-hand." + s, (0, ys[3], z), (0, ys[4], z), "DEF-forearm." + s)]
        return out

    def claim(self, ctx, taken):
        r = ctx["ref"]
        ymin = 0.20 * r.y_arm_max
        zlo = r.z_hip + 0.20 * r.H
        zhi = r.z_hip + 0.40 * r.H
        out = {}
        for s, sg in (("L", 1), ("R", -1)):
            for i in range(ctx["n"]):
                if i in taken:
                    continue
                p = ctx["co"][i]
                if (p.y * sg) > ymin and zlo < p.z < zhi:
                    out[i] = "arm" + s
        return out

    FLAPZ = 0.795   # 肩顶翘边起点（袖山硬边，z 高于此且近躯干者压回 shoulder）

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p0 = ctx["co"][i]
        flap = p0.z > self.FLAPZ and abs(p0.y) < 0.16
        s = sub[-1]
        t = abs(ctx["co"][i].y) / r.y_arm_max   # 归一横向位置
        R = ctx["ramp"]
        if t < 0.24:
            k = R(t, 0.20, 0.24)
            W("DEF-shoulder." + s, i, k)
            W("DEF-chest", i, 1 - k)
        elif t < 0.30:
            k = R(t, 0.24, 0.30)
            W("DEF-upper_arm." + s, i, k)
            W("DEF-shoulder." + s, i, 1 - k)
        elif t < 0.60:
            W("DEF-upper_arm." + s, i, 1.0)
        elif t < 0.655:
            k = R(t, 0.60, 0.655)
            W("DEF-upper_arm." + s, i, 1 - k); W("DEF-forearm." + s, i, k)
        elif t < 0.669:
            k = R(t, 0.655, 0.669)
            W("DEF-forearm." + s, i, k)
            W("DEF-upper_arm." + s, i, 1 - k)
        elif t < 0.833:
            W("DEF-forearm." + s, i, 1.0)
        elif t < 0.852:
            k = R(t, 0.833, 0.852)
            W("DEF-hand." + s, i, k)
            W("DEF-forearm." + s, i, 1 - k)
        else:
            W("DEF-hand." + s, i, 1.0)

    def allowed(self, ctx):
        a = {"DEF-chest"}
        for s in "LR":
            a |= {"DEF-shoulder." + s, "DEF-upper_arm." + s, "DEF-forearm." + s, "DEF-hand." + s}
        return a
