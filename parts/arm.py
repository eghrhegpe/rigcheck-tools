from .base import Part
class Arm(Part):
    name = "arm"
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
        elif t < 0.275: W("DEF-upper_arm."+s, i, 1.0)
        elif t < 0.281: k = R(t, 0.275, 0.281); W("DEF-forearm."+s, i, k); W("DEF-upper_arm."+s, i, 1-k)
        elif t < 0.350: W("DEF-forearm."+s, i, 1.0)
        elif t < 0.358: k = R(t, 0.350, 0.358); W("DEF-hand."+s, i, k); W("DEF-forearm."+s, i, 1-k)
        else: W("DEF-hand."+s, i, 1.0)
    def allowed(self, ctx):
        a = {"DEF-chest"}
        for s in "LR":
            a |= {"DEF-shoulder."+s, "DEF-upper_arm."+s, "DEF-forearm."+s, "DEF-hand."+s}
        return a
