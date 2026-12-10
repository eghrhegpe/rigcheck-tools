"""骨端点离体探针（§二十.161）：两侧全部 deform 骨，一律查。

为什么不能用 /tmp 版本：那份只报了 .L，容易误以为"6/6 通过"其实是 12 个端点只验了一半。

判据：射线奇偶（3 方向多数投票）+ 最近表面距离。
用法: blender -b --factory-startup <file.blend> -P endpoint_probe.py
"""
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

o = [x for x in bpy.data.objects if x.type == "MESH"][0]
rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
me = o.data
M = o.matrix_world
verts = [M @ v.co for v in me.vertices]
polys = [tuple(p.vertices) for p in me.polygons]
bvh = BVHTree.FromPolygons(verts, polys, all_triangles=False)


def parity(co):
    votes = 0
    for d in (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))):
        n, origin = 0, co.copy() + d * 1e-5
        while True:
            hit = bvh.ray_cast(origin, d)
            if hit[0] is None:
                break
            n += 1
            origin = hit[0] + d * 1e-4
            if n > 40:
                break
        votes += 1 if n % 2 == 1 else 0
    return votes >= 2


bad = 0
total = 0
for b in rig.data.bones:
    if not b.use_deform:
        continue
    for tag, co in (("head", M.inverted() @ (rig.matrix_world @ b.head_local)),
                    ("tail", M.inverted() @ (rig.matrix_world @ b.tail_local))):
        p = M @ co
        ok = parity(p)
        near = bvh.find_nearest(p)
        dist = (near[0] - p).length * 1000 if near[0] else -1
        total += 1
        bad += 0 if ok else 1
        print("EP %-22s %-4s %7.1fmm %s" % (b.name, tag, dist, "INSIDE" if ok else "OUTSIDE"))
print("EP SUMMARY endpoints=%d inside=%d outside=%d" % (total, total - bad, bad))
