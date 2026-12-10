from .base import Part
class Skirt(Part):
    name = "skirt"
    def bones(self, ctx):
        return [("DEF-skirt", (0,0,0.63), (0,0,0.45), "DEF-pelvis")]
    def claim(self, ctx, taken):
        out = {}
        for it in ctx["isl"]:
            if it["n"] >= 300 and it["z0"] > 0.42 and it["z1"] < 0.68 and it["rm"] >= 0.12:
                for i in it["vs"]:
                    if i not in taken: out[i] = "skirt"
        return out
    def weight(self, ctx, i, sub, W):
        W("DEF-skirt", i, 1.0)
    def allowed(self, ctx):
        return {"DEF-skirt"}
