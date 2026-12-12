"""pen_over_anim.py — 在**文件自己的烘焙动画**上量裙穿透峰值（裙侧口径）

    blender -b <blend> --factory-startup -P pen_over_anim.py -- [stride=2] [step=1]

为什么单独一个脚本：skirt_verdict 为了量 T-pose 签名会主动清掉 armature 的 action/NLA
（skirt_verdict.py 顶部那几行），清完之后裙就不再跟随烘焙动画 —— 那时再把腿掰到 45°，
裙子停在原地，量出来的穿透是"腿转了、裙没转"的假数（实测 103 点 / 35.5mm，而同一文件
同角度真值是 1 点 / 6.2mm）。所以穿透一律在原始动画上量。

口径：pen_ruler（腿件切骨盆桩+补洞后，三方向射线奇偶判体内，深度取最近面距离）。
输出：一行 PEAK 便于 grep，另写 <out>.json（给了 out 路径时）。
"""
from __future__ import annotations

import json
import os
import sys

import bpy
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import pen_ruler as pl  # noqa: E402
from units_contract import waist_z  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
STRIDE = int(argv[0]) if argv else 2          # 帧步长
STEP = int(argv[1]) if len(argv) > 1 else 1   # 顶点步长
OUT = argv[2] if len(argv) > 2 else None

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene

SKIRTS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
SINGLE = not SKIRTS
SKMASK = None
if SINGLE:
    _ob = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    _g = {vg.name: vg.index for vg in _ob.vertex_groups}
    _sk = {i for n, i in _g.items() if n.startswith("SKIRT-")}
    SKMASK = np.array([sum(g.weight for g in v.groups if g.group in _sk) > 0.5
                       for v in _ob.data.vertices])
    SKIRTS, LEGS = [_ob.name], [_ob.name]


def band_points(dg):
    """裙顶点（世界系）：多件 = part_7 全量 + part_4 裙带（rest z ≤ 腰口）。"""
    pts = []
    if SINGLE:
        ob = bpy.data.objects[SKIRTS[0]]
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        mw = ev.matrix_world
        pts = [mw @ m.vertices[int(i)].co for i in np.where(SKMASK)[0]]
        ev.to_mesh_clear()
        return pts
    for nm in ("tripo_part_7", "tripo_part_4"):
        if nm not in bpy.data.objects:
            continue
        ob = bpy.data.objects[nm]
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        mw = ev.matrix_world
        if nm == "tripo_part_4" and len(ob.data.vertices) == len(m.vertices):
            wz = waist_z()
            idx = [i for i, v in enumerate(ob.data.vertices) if (ob.matrix_world @ v.co).z <= wz]
        else:
            idx = range(len(m.vertices))
        pts += [mw @ m.vertices[i].co for i in idx]
        ev.to_mesh_clear()
    return pts


def leg_trees():
    if SINGLE:
        return [pl.closed(bpy.data.objects[LEGS[0]], arm)]
    return [pl.closed(bpy.data.objects[n], arm) for n in LEGS]


best = {"frame": None, "n": 0, "max_mm": 0.0, "n_all": 0}
curve = []
for f in range(sc.frame_start, sc.frame_end + 1, max(1, STRIDE)):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    pts = band_points(dg)[::max(1, STEP)]
    trees = leg_trees()
    d = np.array([pl.hit_depth(trees, q) * 1000.0 for q in pts])
    n = int((d > 2.0).sum())
    mx = float(d.max()) if len(d) else 0.0
    curve.append({"f": f, "n": n, "max_mm": round(mx, 2), "npts": int(len(pts))})
    if best["frame"] is None or n > best["n"] or (n == best["n"] and mx > best["max_mm"]):
        best = {"frame": f, "n": n, "max_mm": round(mx, 2), "n_all": int(len(pts))}

print("PEAK frame=%s n=%d max=%.1fmm  (npts=%d, stride=%d step=%d)" % (
    best["frame"], best["n"], best["max_mm"], best["n_all"], STRIDE, STEP))
if OUT:
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"blend": bpy.data.filepath, "peak": best, "curve": curve}, fh, ensure_ascii=False, indent=1)
    print("WROTE", OUT)
