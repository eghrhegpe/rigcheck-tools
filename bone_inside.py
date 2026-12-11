"""骨在不在身体里：两种判据交叉验证。

A. 射线奇偶（parity）：从采样点沿 12 个方向打射线，命中次数为奇 = 在壳内。
B. 最近面法线符号：find_nearest 后看 (p-loc)·n 的正负。

单独用哪个都会骗人：本资产半边开放（boundary_edges 49.3%）、法线有翻转，A 在薄壳会漏、
B 在翻法线处会反。所以两边都算，只有**一致**的结论才采信，不一致标 "?"。

用法：blender -b --factory-startup -P bone_inside.py -- <blend> [out.json]
"""
import bpy, sys, json
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
src = a[0]
dst = a[1] if len(a) > 1 else ""
BONES = ("DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck", "Head",
         "DEF-clavicle.L", "DEF-clavicle.R", "DEF-upper_arm.L", "DEF-upper_arm.R",
         "DEF-forearm.L", "DEF-forearm.R", "DEF-hand.L", "DEF-hand.R",
         "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R")

bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
mesh = max([o for o in bpy.data.objects if o.type == 'MESH'], key=lambda m: len(m.data.vertices))
me = mesh.data
verts = [v.co.copy() for v in me.vertices]
faces = [tuple(p.vertices) for p in me.polygons]
bvh = BVHTree.FromPolygons(verts, faces, all_triangles=True, epsilon=0.0)

dirs = [Vector((np.cos(t), np.sin(t), 0.35)).normalized() for t in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
dirs += [Vector((1, 0, 0)), Vector((0, 0, 1)), Vector((0, 0, -1)), Vector((1, 0.3, 0.5)).normalized()]


def parity(p):
    votes = 0
    for d in dirs:
        n, o = 0, p.copy()
        for _ in range(64):
            hit = bvh.ray_cast(o + d * 1e-5, d)
            if hit[0] is None:
                break
            n += 1
            o = hit[0]
        votes += (n % 2 == 1)
    return votes / len(dirs)


def signed(p):
    loc, nor, _i, dist = bvh.find_nearest(p, 3.0)
    if loc is None:
        return None, None
    return (p - loc).dot(nor) < 0, dist


rows = []
for bn in BONES:
    b = arm.data.bones.get(bn)
    if not b:
        continue
    h = np.array(b.head_local)
    t = np.array(b.tail_local)
    per = []
    for u in (0.0, 0.25, 0.5, 0.75, 1.0):
        p = Vector(h + (t - h) * u)
        pr = parity(p)
        sg, dist = signed(p)
        verdict = "?" if sg is None else ("in" if (sg and pr > 0.5) else ("out" if (not sg and pr < 0.5) else "?"))
        per.append({"u": u, "parity": round(pr, 2), "signed": sg,
                    "d_mm": None if dist is None else round(dist * 1000, 1), "v": verdict})
    good = [r for r in per if r["v"] != "?"]
    rows.append({"bone": bn, "in": "%d/%d" % (sum(1 for r in good if r["v"] == "in"), len(per)),
                 "ambiguous": sum(1 for r in per if r["v"] == "?"),
                 "depth_mm": [r["d_mm"] for r in per], "samples": per})
print("BONEINSIDE", json.dumps({"rig": src.split("/")[-1], "rows": rows}, ensure_ascii=False))
if dst:
    json.dump({"rig": src, "rows": rows}, open(dst, "w"), ensure_ascii=False, indent=1)
