from .base import Part
class Skeleton(Part):
    name = "core"
    def bones(self, ctx):
        return [("DEF-pelvis", (0,0,0.42), (0,0,0.52), None),
                ("DEF-spine",  (0,0,0.52), (0,0,0.63), "DEF-pelvis"),
                ("DEF-chest",  (0,0,0.63), (0,0,0.74), "DEF-spine"),
                ("DEF-neck",   (0,0,0.74), (0,0,0.79), "DEF-chest"),
                ("DEF-head",   (0,0,0.79), (0,0,0.95), "DEF-neck")]
    def claim(self, ctx, taken):
        return {}
