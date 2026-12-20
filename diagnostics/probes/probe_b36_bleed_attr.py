"""批36：把 BLEED 顶点按「网格 × 主导骨 × 最近骨」聚族，看残差到底长在哪。

批35 只报计数（全库 725）。这里逐个落明细：网格名、骨对、顶点数、z 区间、距轴距离、gap 中位，
用来区分两类病：①一圈硬绑（如裙摆被绑到腿）②零散串权（个别顶点漏）。

用法：blender -b --factory-startup -P probe_b36_bleed_attr.py -- <glb...> [--json out]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys
from collections import defaultdict

import bpy
import numpy as np

from core.owner import classify
from core.side import (center_bones, geo_side_2d, hip_halfwidth, side_axis,
                       side_of_english, side_of_name)


def analyse(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return {"asset": os.path.basename(path), "skip": "NO_RIG"}
    arm = max(arms, key=lambda o: len(o.data.bones))
    eng = len({side_of_name(b.name) for b in arm.data.bones if side_of_name(b.name)}) < 2
    heads = {b.name: (b.head_local.x * 1000, b.head_local.y * 1000) for b in arm.data.bones}
    axis, mid, _ = side_axis(heads, eng)
    if axis is None:
        return {"asset": os.path.basename(path), "skip": "NO_AXIS"}
    hw = hip_halfwidth(heads, axis, mid, eng)
    eps = 0.30 * hw if hw else 5.0
    segs = {b.name: (np.array([b.head_local.x, b.head_local.y, b.head_local.z]) * 1000,
                     np.array([b.tail_local.x, b.tail_local.y, b.tail_local.z]) * 1000)
            for b in arm.data.bones if b.name.startswith("DEF-")}
    parent_of = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}

    def side_fn(n):
        return side_of_name(n) or (side_of_english(n) if eng else None)

    groups = defaultdict(list)
    for ob in [o for o in bpy.data.objects if o.type == "MESH"
               and any(m.type == "ARMATURE" for m in o.modifiers)]:
        names = [g.name for g in ob.vertex_groups]
        if not names:
            continue
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x * 1000, (mw @ v.co).y * 1000, (mw @ v.co).z * 1000]
                        for v in ob.data.vertices])
        geo = geo_side_2d(pts[:, :2], mid, axis, eps)
        r = classify(pts, W, names, segs, side_fn, geo, parent_of=parent_of)
        b = r["_bleed"]
        if not b.any():
            continue
        idx = np.where(b)[0]
        # 距轴（左右轴）的绝对投影距离，用来看"离身体中轴多远"= 是否在体表内侧
        proj = np.abs((pts[:, :2] - mid) @ axis)
        for i in idx:
            key = (ob.name, r["_dom_name"][i], r["_near_name"][i])
            groups[key].append((pts[i, 2], proj[i], float(r["_gap"][i]), float(r["_d_near"][i]),
                                float(W[i].max())))
    out = []
    for (mesh, dom, near), rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        z = [r[0] for r in rows]
        out.append({"mesh": mesh, "dom": dom, "near": near, "n": len(rows),
                    "z_lo": round(min(z), 1), "z_hi": round(max(z), 1),
                    "z_span": round(max(z) - min(z), 1),
                    "gap_p50": round(float(np.median([r[2] for r in rows])), 1),
                    "dnear_p50": round(float(np.median([r[3] for r in rows])), 1),
                    "w_p50": round(float(np.median([r[4] for r in rows])), 2)})
    return {"asset": os.path.basename(path), "groups": out,
            "total": sum(g["n"] for g in out)}


def main(argv):
    a = list(argv)
    paths, out = [], None
    while a:
        t = a.pop(0)
        if t == "--json":
            out = a.pop(0)
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    fixed = []
    for p in paths:
        if not os.path.isabs(p) and not os.path.exists(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        fixed.append(p)
    res = []
    for p in fixed:
        try:
            res.append(analyse(p))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:200]})
    if out:
        write_json(out, res, indent=1)
    for r in res:
        print("=== %s  total=%s %s" % (r.get("asset"), r.get("total"), r.get("skip", "")))
        for g in (r.get("groups") or [])[:12]:
            print("   %-22s %-20s -> %-20s n=%4d z=%7.1f..%7.1f gap=%5.1f dnear=%5.1f w=%.2f"
                  % (g["mesh"][:22], g["dom"][:20], g["near"][:20], g["n"],
                     g["z_lo"], g["z_hi"], g["gap_p50"], g["dnear_p50"], g["w_p50"]))


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
