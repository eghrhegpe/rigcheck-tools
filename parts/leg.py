from .base import Part
class Leg(Part):
    name = "leg"
    def bones(self, ctx):
        out = []
        for s, sg in (("L", 1), ("R", -1)):
            out += [("DEF-thigh."+s, (0.01, sg*0.050, 0.42), (0.01, sg*0.050, 0.24), "DEF-pelvis"),
                    ("DEF-shin."+s,  (0.01, sg*0.050, 0.24), (0.01, sg*0.050, 0.07), "DEF-thigh."+s),
                    ("DEF-foot."+s,  (0.01, sg*0.050, 0.07), (0.11, sg*0.050, 0.02), "DEF-shin."+s)]
        return out
    def claim(self, ctx, taken):
        out = {}
        for i in range(ctx["n"]):
            p = ctx["co"][i]
            if i in taken or p.z > 0.47: continue
            dL = ((p.y-0.05)**2 + (p.x-0.01)**2) ** 0.5
            dR = ((p.y+0.05)**2 + (p.x-0.01)**2) ** 0.5
            if min(dL, dR) < 0.11: out[i] = "leg" + ("L" if dL <= dR else "R")
        return out
    def weight(self, ctx, i, sub, W):
        s = sub[-1]; z = ctx["co"][i].z; R = ctx["ramp"]
        if z > 0.42: k = R(z, 0.47, 0.42); W("DEF-thigh."+s, i, k); W("DEF-pelvis", i, 1-k)
        elif z > 0.26: W("DEF-thigh."+s, i, 1.0)
        elif z > 0.22: k = R(z, 0.26, 0.22); W("DEF-thigh."+s, i, k); W("DEF-shin."+s, i, 1-k)
        elif z > 0.09: W("DEF-shin."+s, i, 1.0)
        elif z > 0.065: k = R(z, 0.09, 0.065); W("DEF-shin."+s, i, k); W("DEF-foot."+s, i, 1-k)
        else: W("DEF-foot."+s, i, 1.0)
    def allowed(self, ctx):
        a = {"DEF-pelvis"}
        for s in "LR": a |= {"DEF-thigh."+s, "DEF-shin."+s, "DEF-foot."+s}
        return a
