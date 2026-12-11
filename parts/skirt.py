import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import math

from .base import Part


class Skirt(Part):
    """裙：从裙摆种子沿边向上生长的连通壳。

    为什么不是全网格半径扫描：裙、腰、腰带、前襟在同一个连通面上，仅靠半径/高度
    分不开（丛雨正面片会被判给躯干，茉子裙腰会把门限抬高）。改成生长后，边界由
    拓扑决定，裙长/腰径/腰带都不再是超参。
    """
    name = "skirt"

    def bones(self, ctx):
        r = ctx["ref"]
        return [("DEF-skirt", (0, 0, r.z_hip + 0.16 * r.H), (0, 0, r.z_hem), "DEF-pelvis")]

    def claim(self, ctx, taken):
        """按「外壳岛」认领：一个岛只要从腰以下起步、起步处就已经在腿外侧、且整体不高于腰，
        就整岛收（丛雨的裙被切成前片/摆边好几块岛，靠生长跨不过去；茉子的裙本来就是一块）。
        混合岛（跨到头部/手臂的）不收，交给后面的部位。"""
        r = ctx["ref"]
        hi = r.z_hip + 0.12 * r.H
        rin = 1.5 * r.r_shin
        out = {}
        for it in ctx["isl"]:
            if it["n"] < 80:
                continue
            if it["z0"] > r.z_hip + 0.10 * r.H or it["z1"] > r.z_hip + 0.20 * r.H:
                continue
            if it["z1"] < r.z_hem:          # 鞋、袜口这类矮岛不许进裙
                continue
            if it["z0"] < r.z_hem - 0.06 * r.H:   # 从脚底起的长岛（腿+躯干同岛）不许进裙
                continue
            ring = [i for i in it["vs"] if ctx["co"][i].z < it["z0"] + 0.03 * r.H and i not in taken]
            if not ring:
                continue
            rads = sorted(math.hypot(ctx["co"][i].x - r.cx, ctx["co"][i].y - r.cy) for i in ring)
            if rads[len(rads) // 2] < rin:
                continue
            for i in it["vs"]:
                if i in taken or i in out:
                    continue
                if ctx["co"][i].z <= hi:
                    out[i] = "skirt"
        return out

    def weight(self, ctx, i, sub, W):
        r = ctx["ref"]
        p = ctx["co"][i]
        k = ctx["ramp"](p.z, r.z_hip + 0.12 * r.H, r.z_hip)
        W("DEF-skirt", i, 1.0 - 0.25 * k)
        if k > 0:
            W("DEF-pelvis", i, 0.25 * k)

    def allowed(self, ctx):
        return {"DEF-skirt", "DEF-pelvis"}
