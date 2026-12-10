from .base import Part
class Hair(Part):
    name = "hair"
    def bones(self, ctx):
        return [("DEF-hair",   (0.03,0,0.86), (-0.06,0,0.62), "DEF-head"),
                ("DEF-hair.L", (0.02, 0.07,0.84), (0.02, 0.10,0.60), "DEF-head"),
                ("DEF-hair.R", (0.02,-0.07,0.84), (0.02,-0.10,0.60), "DEF-head")]
    def claim(self, ctx, taken):
        out = {}
        for it in ctx["isl"]:
            if it["z1"] > 0.78 and it["z0"] < 0.74 and it["ay"] < 0.16 and it["rm"] < 0.18 and it["n"] >= 200:
                for i in it["vs"]:
                    if i not in taken: out[i] = "hair"
        for i in range(ctx["n"]):
            if i in taken or i in out: continue
            if ctx["co"][i].z > 0.885: out[i] = "hair"
        return out
    def weight(self, ctx, i, sub, W):
        p = ctx["co"][i]; z = p.z; s = "L" if p.y >= 0 else "R"
        if z > 0.86: W("DEF-hair", i, 1.0)
        else:
            k = ctx["ramp"](z, 0.86, 0.62); W("DEF-hair", i, 1-k); W("DEF-hair."+s, i, k)
    def allowed(self, ctx):
        return {"DEF-hair", "DEF-hair.L", "DEF-hair.R"}
