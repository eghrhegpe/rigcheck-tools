from .base import Part
import bmesh as _bm
class Arm(Part):
    name = "arm"
    ELB = 0.278      # 肘位（沿 |y|）
    SPAN = 0.060     # 渐变跨度
    LOOPN = 4        # 每侧插几圈（总 2*LOOPN）

    def prep(self, bm, light):
        zc = [self.ELB - self.SPAN/2 + (k+1)*self.SPAN/(self.LOOPN+1) for k in range(self.LOOPN)]
        cnt = 0
        for sgn in (1, -1):
            for z in zc:
                def inreg(v, sgn=sgn):
                    return (v.co.y * sgn) > 0.15 and v.co.z > 0.68
                geo = [v for v in bm.verts if inreg(v)]
                geo += [e for e in bm.edges if inreg(e.verts[0]) and inreg(e.verts[1])]
                geo += [f for f in bm.faces if all(inreg(v) for v in f.verts)]
                if not geo: continue
                _bm.ops.bisect_plane(bm, geom=geo, plane_co=(0, sgn*z, 0), plane_no=(0, sgn, 0), dist=1e-5)
                bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
                cnt += 1
        return cnt > 0
    def bones(self, ctx):
        out = []
        for s, sg in (("L", 1), ("R", -1)):
            out += [("DEF-shoulder."+s, (0, sg*0.030, 0.77), (0, sg*0.155, 0.77), "DEF-chest"),
                    ("DEF-upper_arm."+s, (0, sg*0.155, 0.77), (0, sg*0.280, 0.77), "DEF-shoulder."+s),
                    ("DEF-forearm."+s, (0, sg*0.280, 0.77), (0, sg*0.355, 0.77), "DEF-upper_arm."+s),
                    ("DEF-hand."+s, (0, sg*0.355, 0.77), (0, sg*0.420, 0.77), "DEF-forearm."+s)]
        return out
    def claim(self, ctx, taken):
        out = {}
        for s, sg in (("L", 1), ("R", -1)):
            for i in range(ctx["n"]):
                if i in taken: continue
                p = ctx["co"][i]
                if (p.y*sg) > 0.085 and 0.68 < p.z < 0.86: out[i] = "arm"+s
        return out
    def weight(self, ctx, i, sub, W):
        s = sub[-1]; t = abs(ctx["co"][i].y); R = ctx["ramp"]
        if t < 0.12: k = R(t, 0.085, 0.12); W("DEF-shoulder."+s, i, k); W("DEF-chest", i, 1-k)
        elif t < 0.20: k = R(t, 0.12, 0.20); W("DEF-upper_arm."+s, i, k); W("DEF-shoulder."+s, i, 1-k)
        elif t < self.ELB - self.SPAN/2: W("DEF-upper_arm."+s, i, 1.0)
        elif t < self.ELB + self.SPAN/2:
            k = R(t, self.ELB - self.SPAN/2, self.ELB + self.SPAN/2)
            W("DEF-forearm."+s, i, k); W("DEF-upper_arm."+s, i, 1-k)
        elif t < 0.350: W("DEF-forearm."+s, i, 1.0)
        elif t < 0.358: k = R(t, 0.350, 0.358); W("DEF-hand."+s, i, k); W("DEF-forearm."+s, i, 1-k)
        else: W("DEF-hand."+s, i, 1.0)
    def allowed(self, ctx):
        a = {"DEF-chest"}
        for s in "LR":
            a |= {"DEF-shoulder."+s, "DEF-upper_arm."+s, "DEF-forearm."+s, "DEF-hand."+s}
        return a
