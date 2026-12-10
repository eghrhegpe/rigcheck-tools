from .base import Part
class Torso(Part):
    name = "torso"
    def claim(self, ctx, taken):
        return {i: "torso" for i in range(ctx["n"]) if i not in taken}
    def weight(self, ctx, i, sub, W):
        z = ctx["co"][i].z; R = ctx["ramp"]
        if z > 0.63: k = R(z, 0.63, 0.66); W("DEF-chest", i, k); W("DEF-spine", i, 1-k)
        elif z > 0.52: k = R(z, 0.52, 0.55); W("DEF-spine", i, k); W("DEF-pelvis", i, 1-k)
        else: W("DEF-pelvis", i, 1.0)
    def allowed(self, ctx):
        return {"DEF-pelvis", "DEF-spine", "DEF-chest"}
