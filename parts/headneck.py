from .base import Part
class HeadNeck(Part):
    name = "headneck"
    def claim(self, ctx, taken):
        out = {}
        for i in range(ctx["n"]):
            if i in taken or i in out: continue
            if ctx["co"][i].z > 0.79: out[i] = "head"
        for i in range(ctx["n"]):
            if i in taken or i in out: continue
            p = ctx["co"][i]
            if p.z > 0.74 and abs(p.y) < 0.07: out[i] = "neck"
        return out
    def weight(self, ctx, i, sub, W):
        z = ctx["co"][i].z
        if sub == "head": W("DEF-head", i, 1.0)
        else:
            k = ctx["ramp"](z, 0.74, 0.77); W("DEF-neck", i, k); W("DEF-chest", i, 1-k)
    def allowed(self, ctx):
        return {"DEF-head", "DEF-neck", "DEF-chest"}
