import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from .base import Part


class Torso(Part):
    name = "torso"

    def claim(self, ctx, taken):
        return {i: "torso" for i in range(ctx["n"]) if i not in taken}

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        z = ctx["co"][i].z
        R = ctx["ramp"]
        zc = r.z_hip + 0.16 * r.H
        zw = r.z_hip + 0.04 * r.H
        if z > zc:
            k = R(z, zc, zc + 0.03 * r.H)
            W("DEF-chest", i, k)
            W("DEF-spine", i, 1 - k)
        elif z > zw:
            k = R(z, zw, zw + 0.03 * r.H)
            W("DEF-spine", i, k)
            W("DEF-pelvis", i, 1 - k)
        else:
            W("DEF-pelvis", i, 1.0)

    def allowed(self, ctx):
        return {"DEF-pelvis", "DEF-spine", "DEF-chest"}
