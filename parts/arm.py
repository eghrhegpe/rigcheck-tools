from .base import Part
import os as _os
import bmesh as _bm


class Arm(Part):
    """臂：横向阈值按 y_arm_max 归一（丛雨 0.39 / 茉子 0.42），竖向按 z_hip 偏移。

    2026-12-10 三处修正（都带实测，见 docs §11.35）：
      1) SH_T 0.25：肩关节原在臂长 0.37（|y|155mm = 2.29 颅宽），落在上臂中段，抬臂看起来
         「上半截不动」；移到 0.25（|y|105mm，与身体肩线 207mm/2 对齐）。
      2) prep()：肘部插环（每侧 LOOPN 圈，跨度 SPAN），把一条硬折摊成圆弧。
      3) FLAPZ：肩顶翘边（袖山硬边）压回 shoulder，否则抬 60° 会在颈侧翻成翅膀。
    """
    name = "arm"
    SH_T = float(_os.environ.get("SH_T", "0.25"))   # 肩关节在臂长的归一位置（三选用）
    ELB = 0.278                                     # 肘位（沿 |y|，袖肘鼓包中心）
    SPAN = 0.060                                    # 肘环分布跨度
    LOOPN = 4                                       # 每侧环数
    FLAPZ = 0.795                                   # 肩顶翘边起点 z

    def _y(self, ctx, k):
        return k * ctx["ref"].y_arm_max

    def bones(self, ctx):
        r = ctx["ref"]
        z = r.z_hip + 0.30 * r.H
        out = []
        for s, sg in (("L", 1), ("R", -1)):
            ys = [self._y(ctx, k) * sg for k in (0.07, self.SH_T, 0.67, 0.845, 1.0)]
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

    def prep(self, bm, light):
        """肘部支撑环：把一条硬折摊成圆弧（bisect 必须同时给 verts+edges+faces）。"""
        zc = [self.ELB - self.SPAN / 2 + (k + 1) * self.SPAN / (self.LOOPN + 1)
              for k in range(self.LOOPN)]
        cnt = 0
        for sgn in (1, -1):
            for y in zc:
                def inreg(v, sgn=sgn):
                    return (v.co.y * sgn) > 0.15 and v.co.z > 0.68
                geo = [v for v in bm.verts if inreg(v)]
                geo += [e for e in bm.edges if inreg(e.verts[0]) and inreg(e.verts[1])]
                geo += [f for f in bm.faces if all(inreg(v) for v in f.verts)]
                if not geo:
                    continue
                _bm.ops.bisect_plane(bm, geom=geo, plane_co=(0, sgn * y, 0),
                                     plane_no=(0, sgn, 0), dist=1e-5)
                bm.verts.ensure_lookup_table()
                bm.edges.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                cnt += 1
        return cnt > 0

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p0 = ctx["co"][i]
        s = sub[-1]
        t = abs(p0.y) / r.y_arm_max      # 归一横向位置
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
            W("DEF-upper_arm." + s, i, 1 - k)
            W("DEF-forearm." + s, i, k)
        elif t < 0.833:
            W("DEF-forearm." + s, i, 1.0)
        elif t < 0.852:
            k = R(t, 0.833, 0.852)
            W("DEF-hand." + s, i, k)
            W("DEF-forearm." + s, i, 1 - k)
        else:
            W("DEF-hand." + s, i, 1.0)
        # 肩顶翘边：硬边整块跟着上臂会在颈侧翻成翅膀，压回 shoulder 主导
        if p0.z > self.FLAPZ and abs(p0.y) < 0.16 and t >= 0.30:
            W("DEF-shoulder." + s, i, 0.75)
            W("DEF-upper_arm." + s, i, 0.25)

    def allowed(self, ctx):
        a = {"DEF-chest"}
        for s in "LR":
            a |= {"DEF-shoulder." + s, "DEF-upper_arm." + s, "DEF-forearm." + s, "DEF-hand." + s}
        return a
