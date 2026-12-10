"""发束穿插测量：A 组顶点有多少落在 B 组网格体内，穿透多深。

用法：
  blender -b --factory-startup -P hair_cross.py -- <src.blend> \
      --a hairF --b hairB [--min-w 0.05] [--obj tripo_part_0]

判据是**内外测试**（沿 +X 射线奇偶计数），不是最近距离阈值 ——
两块布挨着 (<3mm) 和真的穿进去是两件事，只有奇偶计数能分开。
穿透深度用最近点距离近似（穿进去后到表面的距离）。

贴面（<=0.30mm）单列：发束是薄壳，共享发根的顶点会正好落在 B 的面上，
把它们算成"穿透"会把一个 0 穿模的资产报成 4.5% 穿模。
"""
import math
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ONSURF_MM = 0.30


def _groups(obj, prefix):
    return set(vg.index for vg in obj.vertex_groups if vg.name.startswith(prefix))


def _mine(obj, prefixes, min_w):
    """返回 {prefix: set(顶点)}，按权重大于 min_w 归属。"""
    out = {}
    for pre in prefixes:
        ids = _groups(obj, pre)
        out[pre] = set()
        if ids:
            for v in obj.data.vertices:
                for g in v.groups:
                    if g.group in ids and g.weight >= min_w:
                        out[pre].add(v.index)
                        break
    return out


def world_verts(obj, posed=False):
    """返回 (world 顶点表, 面表)。posed=True 时走 evaluated mesh（含骨架变形）。"""
    if not posed:
        return ([obj.matrix_world @ v.co for v in obj.data.vertices],
                [tuple(pl.vertices) for pl in obj.data.polygons])
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    verts = [obj.matrix_world @ v.co for v in me.vertices]
    faces = [tuple(pl.vertices) for pl in me.polygons]
    obj_eval_me = ev.data          # 留在 evaluated 上，别 clear（引用会悬空 → 段错误）
    del obj_eval_me
    return verts, faces


def penetration(obj, a_pre, b_pre, min_w=0.05, tol_mm=ONSURF_MM, posed=False):
    """A 组顶点落在 B 组网格体内的部分。

    返回 dict(a, b, bvh, inside=set, depth={i: mm}, onsurf=set, faces)。
    `inside` 只含真穿透（深度 > tol_mm），`onsurf` 是贴面那一批。
    """
    mine = _mine(obj, [a_pre, b_pre], min_w)
    a_ids, b_ids = mine[a_pre], mine[b_pre]
    verts_w, polys = world_verts(obj, posed)
    b_faces = [p for p in polys if all(i in b_ids for i in p)]
    if not a_ids or not b_faces:
        return None
    bvh = BVHTree.FromPolygons(verts_w, b_faces, all_triangles=False)

    def _inside(p):
        hits, origin = 0, p.copy()
        d = Vector((1.0, 0.0, 0.0))
        for _ in range(64):
            loc, _nor, fi, _dist = bvh.ray_cast(origin, d)
            if fi is None:
                break
            hits += 1
            origin = loc + d * 1e-6
        return hits % 2 == 1

    inside, onsurf, depth = set(), set(), {}
    for i in a_ids:
        p = verts_w[i]
        if not _inside(p):
            continue
        loc, _n, _f, _d = bvh.find_nearest(p)
        dmm = (p - loc).length * 1000.0 if loc is not None else 0.0
        if dmm <= tol_mm:
            onsurf.add(i)
        else:
            inside.add(i)
            depth[i] = dmm
    return {"a": a_ids, "b": b_ids, "bvh": bvh, "inside": inside,
            "onsurf": onsurf, "depth": depth, "faces": b_faces,
            "verts_w": verts_w}


def _arg(name, default=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else default
    return default


def main():
    bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
    obj = bpy.data.objects[_arg("--obj", "tripo_part_0")]
    a_pre, b_pre = _arg("--a", "hairF"), _arg("--b", "hairB")
    pose = _arg("--pose", "")
    if pose:
        arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
                  key=lambda a: len([c for c in a.children if c.type == "MESH"]))
        for item in pose.split(","):
            name, rot = item.split(":")
            ang, axis = float(rot[:-1]), rot[-1]
            pb = arm.pose.bones[name]
            pb.rotation_mode = "XYZ"
            pb.rotation_euler[{"X": 0, "Y": 1, "Z": 2}[axis]] = math.radians(ang)
        bpy.context.view_layer.update()
        print(f"CROSS_POSE {pose}")
    r = penetration(obj, a_pre, b_pre, float(_arg("--min-w", "0.05")), posed=bool(pose))
    if r is None:
        print(f"CROSS_FAIL a={a_pre} b={b_pre} 组或整面为空")
        return 2
    ds = sorted(r["depth"].values())
    p95 = ds[int(len(ds) * 0.95)] if ds else 0.0
    n_in = len(r["inside"]) + len(r["onsurf"])
    print(f"CROSS a={a_pre}* ({len(r['a'])}v) b={b_pre}* ({len(r['faces'])}f) "
          f"inside={n_in} ({100.0 * n_in / max(1, len(r['a'])):.1f}%) "
          f"depth max={ds[-1] if ds else 0.0:.2f}mm "
          f"mean={sum(ds) / len(ds) if ds else 0.0:.2f}mm p95={p95:.2f}mm "
          f"真穿透={len(r['inside'])} 贴面={len(r['onsurf'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
