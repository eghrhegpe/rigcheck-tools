import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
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
    SPAN = float(_os.environ.get("SPAN", "0.060"))   # 肘环分布跨度 = 肘部权重渐变宽度
    LOOPN = int(_os.environ.get("LOOPN", "4"))        # 每侧环数
    ARMPIT = float(_os.environ.get("ARMPIT", "1"))    # 腋下 chest 承接强度（0=关）
    # 腋下支撑环：实测无效（见 docs §11.36），默认 0；留参数供后续再验
    ARMPITN = int(_os.environ.get("ARMPITN", "0"))    # 腋下支撑环圈数（每侧）
    AY0, AY1 = 0.100, 0.142                           # 腋下环的 |y| 起止（t<0.34）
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

    def _rings(self, bm, ys, zlo, ylo):
        cnt = 0
        for sgn in (1, -1):
            for y in ys:
                def inreg(v, sgn=sgn):
                    return (v.co.y * sgn) > ylo and v.co.z > zlo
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
        return cnt

    def prep(self, bm, light):
        """肘部支撑环：把一条硬折摊成圆弧（bisect 必须同时给 verts+edges+faces）。"""
        zc = [self.ELB - self.SPAN / 2 + (k + 1) * self.SPAN / (self.LOOPN + 1)
              for k in range(self.LOOPN)]
        cnt = self._rings(bm, zc, 0.68, 0.15)          # 肘环：|y|>0.15
        if self.ARMPITN > 0:                            # 腋下环：只切袖底靠躯干那段（t<0.34）
            ay = [self.AY0 + k * (self.AY1 - self.AY0) / max(1, self.ARMPITN - 1)
                  for k in range(self.ARMPITN)]
            cnt += self._rings(bm, ay, 0.68, 0.088)
        return cnt > 0

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p0 = ctx["co"][i]
        s = sub[-1]
        t = abs(p0.y) / r.y_arm_max      # 归一横向位置
        R = ctx["ramp"]
        e0 = (self.ELB - self.SPAN / 2) / r.y_arm_max   # 肘渐变内缘
        e1 = (self.ELB + self.SPAN / 2) / r.y_arm_max   # 肘渐变外缘
        pairs = []

        def P(b, w):
            pairs.append((b, w))

        if t < 0.24:
            k = R(t, 0.20, 0.24)
            P("DEF-shoulder." + s, k)
            P("DEF-chest", 1 - k)
        elif t < 0.30:
            k = R(t, 0.24, 0.30)
            P("DEF-upper_arm." + s, k)
            P("DEF-shoulder." + s, 1 - k)
        elif t < e0:
            P("DEF-upper_arm." + s, 1.0)
        elif t < e1:
            k = R(t, e0, e1)
            P("DEF-upper_arm." + s, 1 - k)
            P("DEF-forearm." + s, k)
        elif t < 0.833:
            P("DEF-forearm." + s, 1.0)
        elif t < 0.852:
            k = R(t, 0.833, 0.852)
            P("DEF-hand." + s, k)
            P("DEF-forearm." + s, 1 - k)
        else:
            P("DEF-hand." + s, 1.0)

        # 肩顶翘边：硬边整块跟着上臂会在颈侧翻成翅膀，压回 shoulder 主导
        if p0.z > self.FLAPZ and abs(p0.y) < 0.16 and t >= 0.30:
            pairs = [("DEF-shoulder." + s, 0.75), ("DEF-upper_arm." + s, 0.25)]

        # 腋下：袖底靠躯干那一条，整圈跟转会把腋下压成一团；交一部分给 chest
        zarm = r.z_hip + 0.355 * r.H
        if self.ARMPIT > 0 and p0.z < zarm and t < 0.34:
            c = 0.65 * self.ARMPIT * (1 - R(t, 0.22, 0.34))
            if c > 0.02:
                pairs = [(b, w * (1 - c)) for b, w in pairs] + [("DEF-chest", c)]

        for b, w in pairs:
            if w > 1e-6:
                W(b, i, w)

    def allowed(self, ctx):
        a = {"DEF-chest"}
        for s in "LR":
            a |= {"DEF-shoulder." + s, "DEF-upper_arm." + s, "DEF-forearm." + s, "DEF-hand." + s}
        return a
