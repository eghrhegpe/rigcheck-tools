"""穿插测量：A 组顶点有多少落在 B 组网格体内，穿透多深。

两种用法：

1) 同一对象内两组（发束互穿）：
   blender -b --factory-startup -P hair_cross.py -- <src.blend> \
       --a hairB --b hairF [--min-w 0.05] [--pose Head:30X]

2) 跨对象（头发 ↔ 身体/肩/背）：
   blender -b --factory-startup -P hair_cross.py -- <src.blend> \
       --a hairB --a-obj tripo_part_0 --b-obj "tripo_part_4,tripo_part_16" [--pose ...]
   `--a ""` 表示整件（不按顶点组过滤）。

判据是**内外测试**（沿 +X 射线奇偶计数），不是最近距离阈值 ——
两块布挨着 (<3mm) 和真的穿进去是两件事，只有奇偶计数能分开。
穿透深度用最近点距离近似（穿进去后到表面的距离）。

贴面（<=0.30mm）单列：发束是薄壳，共享发根的顶点会正好落在 B 的面上，
把它们算成"穿透"会把一个 0 穿模的资产报成 4.5% 穿模。
"""
import math
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ONSURF_MM = 0.30


def _groups(obj, prefix):
    if not prefix:
        return None
    return set(vg.index for vg in obj.vertex_groups if vg.name.startswith(prefix))


def _mine(obj, prefix, min_w):
    ids = _groups(obj, prefix)
    if ids is None:
        return set(range(len(obj.data.vertices)))
    out = set()
    for v in obj.data.vertices:
        for g in v.groups:
            if g.group in ids and g.weight >= min_w:
                out.add(v.index)
                break
    return out


def world_verts(obj, posed=False):
    """返回 (world 顶点表, 面索引表)。posed=True 走 evaluated mesh（含骨架变形）。"""
    if not posed:
        return ([obj.matrix_world @ v.co for v in obj.data.vertices],
                [tuple(pl.vertices) for pl in obj.data.polygons])
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    verts = [obj.matrix_world @ v.co for v in me.vertices]
    faces = [tuple(pl.vertices) for pl in me.polygons]
    return verts, faces


def penetration(obj, a_pre, b_pre, min_w=0.05, tol_mm=ONSURF_MM, posed=False):
    """同对象内：A 组顶点落在 B 组壳体内的部分。"""
    a_ids = _mine(obj, a_pre, min_w)
    b_ids = _mine(obj, b_pre, min_w)
    verts_w, polys = world_verts(obj, posed)
    b_faces = [p for p in polys if all(i in b_ids for i in p)]
    if not a_ids or not b_faces:
        return None
    bvh = BVHTree.FromPolygons(verts_w, b_faces, all_triangles=False)
    return _probe(bvh, verts_w, a_ids, tol_mm, {"b": b_ids, "faces": b_faces})


def penetration_multi(obj_a, a_pre, objs_b, min_w=0.05, tol_mm=ONSURF_MM, posed=False):
    """跨对象：obj_a 的 A 组顶点 vs objs_b 合并网格（身体/肩/背）。"""
    a_ids = _mine(obj_a, a_pre, min_w)
    if not a_ids:
        return None
    a_world, _ = world_verts(obj_a, posed)
    b_verts, b_faces, off = [], [], 0
    for ob in objs_b:
        vw, fc = world_verts(ob, posed)
        b_verts.extend(vw)
        b_faces.extend([tuple(i + off for i in f) for f in fc])
        off += len(vw)
    if not b_faces:
        return None
    bvh = BVHTree.FromPolygons(b_verts, b_faces, all_triangles=False)
    return _probe(bvh, a_world, a_ids, tol_mm, {"b": None, "faces": b_faces})


def _probe(bvh, verts_w, a_ids, tol_mm, extra):
    def _inside(p):
        hits, origin = 0, p.copy()
        d = Vector((1.0, 0.0, 0.0))
        for _ in range(128):
            loc, _nor, fi, _dist = bvh.ray_cast(origin, d)
            if fi is None:
                break
            hits += 1
            origin = loc + d * 1e-6
        return hits % 2 == 1

    inside, onsurf, depth = set(), set(), {}
    nearest = {}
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
            if loc is not None:
                nearest[i] = loc.copy()
    out = {"a": a_ids, "bvh": bvh, "bvh_verts": None, "inside": inside,
           "onsurf": onsurf, "depth": depth, "verts_w": verts_w, "nearest": nearest}
    out.update(extra)
    return out


def _arg(name, default=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in argv:
        i = argv.index(name)
        return argv[i + 1] if i + 1 < len(argv) else default
    return default


def _pose(arm, spec):
    for item in spec.split(","):
        name, rot = item.split(":")
        ang, axis = float(rot[:-1]), rot[-1]
        pb = arm.pose.bones[name]
        pb.rotation_mode = "XYZ"
        pb.rotation_euler[{"X": 0, "Y": 1, "Z": 2}[axis]] = math.radians(ang)
    bpy.context.view_layer.update()


def main():
    bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
    a_obj = bpy.data.objects[_arg("--a-obj", _arg("--obj", "tripo_part_0"))]
    a_pre = _arg("--a", "hairF")
    b_pre = _arg("--b", "hairB")
    b_objs_spec = _arg("--b-obj", "")
    pose = _arg("--pose", "")
    if pose:
        arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
                  key=lambda a: len([c for c in a.children if c.type == "MESH"]))
        _pose(arm, pose)
        print(f"CROSS_POSE {pose}")
    posed = bool(pose)

    if b_objs_spec:
        want = [x.strip() for x in b_objs_spec.split(",") if x.strip()]
        # 精确名优先；只有带 `*` 才是前缀（`tripo_part_4` 曾把 part_40..49 全拉进来）
        b_objs = []
        for n in want:
            if n.endswith("*"):
                b_objs += [o for o in bpy.data.objects
                           if o.type == "MESH" and o.name.startswith(n[:-1])]
            else:
                b_objs += [o for o in bpy.data.objects if o.type == "MESH" and o.name == n]
        seen, uniq = set(), []
        for o in b_objs:
            if o.name not in seen:
                seen.add(o.name)
                uniq.append(o)
        r = penetration_multi(a_obj, a_pre, uniq, posed=posed)
        b_label = "+".join(o.name for o in uniq)
    else:
        r = penetration(a_obj, a_pre, b_pre, posed=posed)
        b_label = b_pre + "*"
    if r is None:
        print(f"CROSS_FAIL a={a_pre} b={b_label} 组或整面为空")
        return 2
    ds = sorted(r["depth"].values())
    p95 = ds[int(len(ds) * 0.95)] if ds else 0.0
    n_in = len(r["inside"]) + len(r["onsurf"])
    print(f"CROSS a={a_pre or 'ALL'}* ({len(r['a'])}v) b={b_label} ({len(r['faces'])}f) "
          f"inside={n_in} ({100.0 * n_in / max(1, len(r['a'])):.1f}%) "
          f"depth max={ds[-1] if ds else 0.0:.2f}mm "
          f"mean={sum(ds) / len(ds) if ds else 0.0:.2f}mm p95={p95:.2f}mm "
          f"真穿透={len(r['inside'])} 贴面={len(r['onsurf'])}")
    if r["inside"] and _arg("--bands", ""):
        import collections
        zs = [r["verts_w"][i].z for i in r["inside"]]
        ys = [r["verts_w"][i].y for i in r["inside"]]
        lo, hi = min(zs), max(zs)
        step = max((hi - lo) / 6.0, 1e-4)
        hist = collections.Counter(int((z - lo) / step) for z in zs)
        print("CROSS_BANDS z[%.3f,%.3f] y[%+.3f,%+.3f] " % (lo, hi, min(ys), max(ys)) +
              " ".join("%.3f:%d" % (lo + (k + 0.5) * step, hist[k]) for k in range(6)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
