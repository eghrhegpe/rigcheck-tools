import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from .base import Part


class HeadNeck(Part):
    name = "headneck"

    def claim(self, ctx, taken):
        r = ctx["ref"]
        zhead = r.z_hip + 0.32 * r.H
        zneck = r.z_hip + 0.27 * r.H
        yneck = 1.05 * abs(r.yL)
        out = {}
        for i in range(ctx["n"]):
            if i in taken or i in out:
                continue
            if ctx["co"][i].z > zhead:
                out[i] = "head"
        for i in range(ctx["n"]):
            if i in taken or i in out:
                continue
            p = ctx["co"][i]
            if p.z > zneck and abs(p.y) < yneck:
                out[i] = "neck"
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        z = ctx["co"][i].z
        zneck = r.z_hip + 0.27 * r.H
        if sub == "head":
            W("DEF-head", i, 1.0)
        else:
            k = ctx["ramp"](z, zneck, zneck + 0.03 * r.H)
            W("DEF-neck", i, k)
            W("DEF-chest", i, 1 - k)

    def allowed(self, ctx):
        return {"DEF-head", "DEF-neck", "DEF-chest"}
