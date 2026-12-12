# -*- coding: utf-8 -*-
"""骨在不在身体里（交叉验证版）：射线奇偶 + 最近面法线符号，只采信一致的结论。

与 bone_inside.py 的距离口径并行跑：本资产半边开放（boundary_edges 49.3%）、法线有翻转，
parity 在薄壳会漏、signed 在翻法线处会反，两边不一致标 "?"。
产品口径仍是 distance（docs/776）；本文件只作对照，不改写 bone_inside 的公开 API。

用法：blender -b --factory-startup -P bone_inside_parity.py -- <blend> [out.json]
"""
import sys
import json

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Vector
from mathutils.bvhtree import BVHTree

BONES = ("DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck", "Head",
         "DEF-clavicle.L", "DEF-clavicle.R", "DEF-upper_arm.L", "DEF-upper_arm.R",
         "DEF-forearm.L", "DEF-forearm.R", "DEF-hand.L", "DEF-hand.R",
         "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R")
US = (0.0, 0.25, 0.5, 0.75, 1.0)
DIRS = [Vector((np.cos(t), np.sin(t), 0.35)).normalized()
        for t in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
DIRS += [Vector((1, 0, 0)), Vector((0, 0, 1)), Vector((0, 0, -1))]


def parity(bvh, p):
    """12 个方向射线，命中次数为奇的占比。"""
    votes = 0
    for d in DIRS:
        n, o = 0, p.copy()
        for _ in range(64):
            hit = bvh.ray_cast(o + d * 1e-5, d)
            if hit[0] is None:
                break
            n += 1
            o = hit[0]
        votes += (n % 2 == 1)
    return votes / len(DIRS)


def signed(bvh, p):
    loc, nor, _i, dist = bvh.find_nearest(p, 3.0)
    if loc is None:
        return None, None
    return (p - loc).dot(nor) < 0, dist


def sweep(arm, bvh):
    rows = []
    for bn in BONES:
        b = arm.data.bones.get(bn)
        if not b:
            continue
        h, t = np.array(b.head_local), np.array(b.tail_local)
        per = []
        for u in US:
            p = Vector(h + (t - h) * u)
            pr = parity(bvh, p)
            sg, dist = signed(bvh, p)
            if sg is None:
                v = "?"
            elif sg and pr > 0.5:
                v = "in"
            elif not sg and pr < 0.5:
                v = "out"
            else:
                v = "?"
            per.append({"u": u, "parity": round(pr, 2), "signed": sg,
                        "d_mm": None if dist is None else round(dist * 1000, 1), "v": v})
        good = [r for r in per if r["v"] != "?"]
        rows.append({"bone": bn,
                     "in": "%d/%d" % (sum(1 for r in good if r["v"] == "in"), len(per)),
                     "ambiguous": sum(1 for r in per if r["v"] == "?"),
                     "depth_mm": [r["d_mm"] for r in per], "samples": per})
    return rows


def bvh_of(mesh):
    me = mesh.data
    verts = [v.co.copy() for v in me.vertices]
    faces = [tuple(p.vertices) for p in me.polygons]
    return BVHTree.FromPolygons(verts, faces, all_triangles=True, epsilon=0.0)


def main(argv=None):
    a = list(argv) if argv is not None else sys.argv[sys.argv.index("--") + 1:]
    if not a:
        print("用法：blender -b -P bone_inside_parity.py -- <blend> [out.json]")
        return 2
    src, dst = a[0], (a[1] if len(a) > 1 else "")
    bpy.ops.wm.open_mainfile(filepath=src)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'],
               key=lambda m: len(m.data.vertices))
    rows = sweep(arm, bvh_of(mesh))
    print("BONEINSIDE", json.dumps({"rig": src.split("/")[-1], "rows": rows}, ensure_ascii=False))
    if dst:
        write_json(dst, {'rig': src, 'rows': rows}, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
