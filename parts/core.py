import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from .base import Part


class Skeleton(Part):
    """躯干链：位置全部由 ref（z_hip / H / z1）推，不写死 0.42/0.52/0.63/0.74。"""
    name = "core"

    def bones(self, ctx):
        r = ctx["ref"]
        hip = r.z_hip
        f = lambda k: hip + k * r.H
        return [("DEF-pelvis", (0, 0, hip - 0.06 * r.H), (0, 0, hip + 0.04 * r.H), None),
                ("DEF-spine", (0, 0, hip + 0.04 * r.H), (0, 0, f(0.16)), "DEF-pelvis"),
                ("DEF-chest", (0, 0, f(0.16)), (0, 0, f(0.27)), "DEF-spine"),
                ("DEF-neck", (0, 0, f(0.27)), (0, 0, f(0.32)), "DEF-chest"),
                ("DEF-head", (0, 0, f(0.32)), (0, 0, r.z1 - 0.05 * r.H), "DEF-neck")]

    def claim(self, ctx, taken):
        return {}
