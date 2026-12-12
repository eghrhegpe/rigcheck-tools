# -*- coding: utf-8 -*-
"""mesh_si.py — 真三角-三角自交探针（BVH），并给出「粗检漏掉多少」的对照读数

    blender -b v3.blend -P _rigcheck/mesh_si.py -- --side L --curl 0 --json si.json

为什么需要它：`mesh_guard.near_nonadjacent` 只测「有顶点移动过」的邻域，rest 态的自折
（引数 moved 为空）一律读 0；且它不做三角求交，细长三角斜穿抓不到。茉子 v3 实测：
L rest 粗检 0 / 真求交 35 面穿深 4.09mm；L 20° 粗检 4 / 真求交 98 对 7.58mm。
差别不是量级噪声，是「看不见」与「看得见」的差别——外扩/切蹼这类处置只能靠它判。

口径：
  real_pairs   非邻接（不共享顶点）面的三角求交对
  pen_max_mm   命中对「质心到另一三角所在平面」的最大距离，即穿深下限估计
  by_finger_pair  按权重最大指骨归组，带 span_mm（命中区跨度）以便判断是同一根内自折还是两指互穿
  coarse_self_int 同参数下 mesh_guard 的读数，用来看粗检漏了多少

判读：pen_max < 0.1mm 且 real_pairs 个位数 = 贴面（可接受）；同指内自折 = 缝合/折叠问题，
外扩指缝无用；两指互穿 = 缝宽/弯轴问题，才谈得上外扩。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
import bpy
from mathutils.bvhtree import BVHTree

HERE = "/home/user/dev/AI-3d-model-library/_rigcheck"
from hand import hand_pose as hp
from weight import weight_cross as wc
from rigcheck_util import parse_kv_argv


def finger_key(name, side):
    if not wc.is_finger(name, side):
        return None
    return name.split(".")[0].replace("DEF-", "")     # f1 / thumb


def face_finger(m, arm, side):
    """每面归到权重最大的指骨（无指骨权重归 palm）。"""
    g2f = {nm: finger_key(nm, side)
           for nm in [vg.name for vg in m.vertex_groups]}
    out = []
    for p in m.data.polygons:
        acc = {}
        for vi in p.vertices:
            for g in m.data.vertices[vi].groups:
                nm = m.vertex_groups[g.group].name
                k = g2f.get(nm)
                if k:
                    acc[k] = max(acc.get(k, 0.0), g.weight)
        out.append(max(acc, key=acc.get) if acc else "palm")
    return out


def tri_pen(a, b, nrm):
    """三角形 a 穿过 b 所在平面的深度（质心到平面距离，取正穿越）。"""
    c = a.mean(axis=0)
    d = float(np.dot(c - b[0], nrm))
    return abs(d)


def main():
    o = parse_kv_argv()
    side = str(o.get("side", "R"))
    deg = float(o.get("curl", 20))
    part = "arm_" + side
    arm = next(x for x in bpy.data.objects if x.type == "ARMATURE"
               and ("DEF-hand." + side) in x.data.bones)
    m = bpy.data.objects[part]
    for b in arm.pose.bones:
        b.rotation_mode = "QUATERNION"
        from mathutils import Matrix
        b.matrix_basis = Matrix.Identity(4)
    for f in [b for b in arm.pose.bones if wc.is_finger(b.name, side)]:
        if abs(deg) > 1e-6:
            hp.curl_bone(f, deg)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = m.evaluated_get(dg)
    me = ev.to_mesh()
    V = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    F = [tuple(p.vertices) for p in me.polygons]
    groups = face_finger(m, arm, side)
    tree = BVHTree.FromPolygons([tuple(x) for x in V], F, all_triangles=False, epsilon=0.0)
    pairs = tree.overlap(tree)
    vadj = {}
    for a, b in [(e.vertices[0], e.vertices[1]) for e in me.edges]:
        vadj.setdefault(a, set()).add(b)
        vadj.setdefault(b, set()).add(a)

    def adjacent(i, j):
        return len(set(F[i]) & set(F[j])) > 0

    real = [(i, j) for i, j in pairs if i < j and not adjacent(i, j)]
    by_pair = {}
    pens = []
    for i, j in real:
        a, b = np.array([V[k] for k in F[i]]), np.array([V[k] for k in F[j]])
        nrm = np.cross(b[1] - b[0], b[2] - b[0])
        ln = np.linalg.norm(nrm)
        if ln < 1e-12:
            continue
        nrm = nrm / ln
        p = tri_pen(a, b, nrm)
        pens.append(p)
        k = tuple(sorted((groups[i], groups[j])))
        e = by_pair.setdefault(k, {"pairs": 0, "max_mm": 0.0, "lo": a.mean(axis=0), "hi": a.mean(axis=0)})
        e["lo"] = np.minimum(e["lo"], a.mean(axis=0))
        e["hi"] = np.maximum(e["hi"], a.mean(axis=0))
        e["pairs"] += 1
        e["max_mm"] = max(e["max_mm"], p * 1000)

    # 粗检口径复算（与 hand_pose 同参）供对照
    import mesh_guard as mgc
    V0 = np.array([m.matrix_world @ v.co for v in m.data.vertices], float)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    mv = mgc.moved_indices(V0, V)
    coarse = int(mgc.near_nonadjacent(V, E, mv, tol=0.002))

    res = {"side": side, "curl": deg, "faces": len(F),
           "coarse_self_int": coarse,
           "real_pairs": len(real),
           "pen_max_mm": round(max(pens) * 1000, 3) if pens else 0.0,
           "pen_p95_mm": round(float(np.percentile(pens, 95)) * 1000, 3) if pens else 0.0,
           "by_finger_pair": {"/".join(k): {"pairs": v["pairs"], "max_mm": round(v["max_mm"], 2),
                                            "span_mm": [round(float(x) * 1000, 1) for x in (v["hi"] - v["lo"])]}
                              for k, v in sorted(by_pair.items(), key=lambda x: -x[1]["pairs"])}}
    print("SI " + json.dumps(res, ensure_ascii=False))
    out = str(o.get("json", ""))
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    ev.to_mesh_clear()


if __name__ == "__main__":
    main()
