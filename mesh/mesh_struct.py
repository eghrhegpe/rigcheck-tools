# -*- coding: utf-8 -*-
"""mesh_struct.py — 网格结构统计（rest 态，不需要姿态/骨架）

回答的是「这块网格本身能不能承载权重过渡」，而不是「某次摆姿拉了多少」：
  · 壳（连通分量）数量与体积占比——拆件是否干净、有没有意外合并
  · 开口边 / 非流形边——前者是壳边界，后者抬权重必撕
  · 每高程带的**环距**（带内边长中位）——这一带的可分辨尺度
  · 每带的**可容纳带宽**：把 40mm 抬脚、3.69mm 目标折成 need = ring×40/3.69
    若 need 超过该带高度，则该带物理上放不下达标过渡带（密度不足，不是权重问题）
  · 权重硬切边（两端权重 L1 距离 >0.9 且主骨不同）按带计数

用法：blender -b --factory-startup -P mesh_struct.py -- <blend|glb> [--json out.json]
      [--bands 10] [--disp 40] [--target 3.69]
输出：STRUCT {json}；逐带一行打印 BAND 便于肉眼比。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib
import bpy
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import topo  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC = argv[0] if argv else ""
OUT, NB, DISP, TARGET = None, 10, 40.0, 3.69
for i, a in enumerate(argv):
    if a == "--json" and i + 1 < len(argv):
        OUT = argv[i + 1]
    if a == "--bands" and i + 1 < len(argv):
        NB = int(argv[i + 1])
    if a == "--disp" and i + 1 < len(argv):
        DISP = float(argv[i + 1])
    if a == "--target" and i + 1 < len(argv):
        TARGET = float(argv[i + 1])

if SRC.lower().endswith((".glb", ".gltf")):
    bpy.ops.import_scene.gltf(filepath=SRC)
else:
    bpy.ops.wm.open_mainfile(filepath=SRC)

meshes = [o for o in bpy.data.objects if o.type == 'MESH']
ob = max(meshes, key=lambda o: len(o.data.vertices))
me = ob.data
nv = len(me.vertices)
npoly = len(me.polygons)

co = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices])
faces = np.array([tuple(p.vertices) for p in me.polygons], dtype=object)
E = np.array([e.vertices[:] for e in me.edges], dtype=np.int64)

labels, sizes = topo.components(nv, E)
bset = topo.boundary_edges(faces)
nmset = topo.nonmanifold_edges(faces)
val = topo.valence(nv, E)

names = [g.name for g in ob.vertex_groups]
gidx = {g.index: g.name for g in ob.vertex_groups}


def wd(vi):
    return {gidx[g.group]: g.weight for g in me.vertices[vi].groups if g.weight > 1e-4}


def topn(vi):
    return riglib.topn_weight(wd(vi), vi)


z = co[:, 2]
zmin, zmax = float(z.min()), float(z.max())
H = zmax - zmin
band_h = H / NB

# 壳体积占比（按顶点数近似；bbox 供肉眼看尺）
shells = []
for k in range(len(sizes)):
    m = labels == k
    if not m.any():
        continue
    sub = co[m]
    shells.append({"id": int(k), "verts": int(sizes[k]),
                   "share": round(float(sizes[k]) / nv, 4),
                   "bbox_mm": [round(float(x), 1) for x in
                               (sub.max(0) - sub.min(0)) * 1000]})

# 分带：环距、硬切边、容量
bands = []
for k in range(NB):
    lo, hi = zmin + k * band_h, zmin + (k + 1) * band_h
    ring, ring_n = topo.band_ring(co, E, lo, hi)
    m = (z >= lo) & (z < hi)
    # 硬切边：两端主骨不同、权重 L1 距离 >0.9
    hard, hard_top = 0, {}
    eo = E[(z[E[:, 0]] >= lo) & (z[E[:, 0]] < hi) & (z[E[:, 1]] >= lo) & (z[E[:, 1]] < hi)]
    for a, b in eo:
        ta, wa = topn(int(a))
        tb, wb = topn(int(b))
        if ta == tb or not ta or not tb:
            continue
        if topo.wjump(wd(int(a)), wd(int(b))) > 0.9:
            hard += 1
            key = "|".join(sorted((ta, tb)))
            hard_top[key] = hard_top.get(key, 0) + 1
    cap = topo.band_capacity(ring * 1000.0 if ring else None, DISP, TARGET)
    fits = bool(cap and cap["need_band_mm"] <= band_h * 1000)
    bands.append({
        "band": f"{k / NB:.2f}-{(k + 1) / NB:.2f}",
        "z_mm": [round(lo * 1000, 1), round(hi * 1000, 1)],
        "verts": int(m.sum()), "edges": ring_n,
        "ring_mm": cap["ring_mm"] if cap else None,
        "need_band_mm": cap["need_band_mm"] if cap else None,
        "band_h_mm": round(band_h * 1000, 1),
        "fits": fits,
        "hard_edges": hard,
        "hard_top": dict(sorted(hard_top.items(), key=lambda t: -t[1])[:3]),
    })

# ---- 全件权重梯度谱 + 硬切骨对分解 ----
wcache = {v.index: wd(v.index) for v in me.vertices}
tcache = {i: topn(i) for i in wcache}
wj_all, pair_cnt, zero_w = [], {}, 0
for a, b in E:
    ta, wa = tcache[int(a)]
    tb, wb = tcache[int(b)]
    if ta == "-" or tb == "-":
        zero_w += 1
        continue
    w = topo.wjump(wcache[int(a)], wcache[int(b)])
    wj_all.append(w)
    if ta != tb and w > 0.9:
        key = "|".join(sorted((ta, tb)))
        pair_cnt[key] = pair_cnt.get(key, 0) + 1
wj = np.array(wj_all) if wj_all else np.zeros(1)
grad = {f"p{q}": round(float(np.percentile(wj, q)), 3) for q in (10, 50, 90, 99)}
grad.update({"share_gt0.9": round(float(np.mean(wj > 0.9)), 4),
             "share_gt0.5": round(float(np.mean(wj > 0.5)), 4),
             "share_lt0.2": round(float(np.mean(wj < 0.2)), 4),
             "no_weight_edges": int(zero_w)})

res = dict(file=SRC.split("/")[-1], mesh=ob.name, verts=nv, polys=npoly, edges=len(E),
           H_mm=round(H * 1000, 1), z0_mm=round(zmin * 1000, 1),
           shells_n=len(shells), shells=shells[:6],
           boundary_edges=int(len(bset)), nonmanifold_edges=int(len(nmset)),
           valence={f"p{q}": int(np.percentile(val, q)) for q in (50, 90, 99)},
           valence_max=int(val.max()),
           valence_degen=int((val <= 1).sum()),
           edge_len_mm={f"p{q}": round(float(np.percentile(topo.edge_lengths(co, E), q)) * 1000, 2)
                        for q in (10, 50, 90, 99)},
           bands=bands,
           wgrad=grad,
           hard_pairs=dict(sorted(pair_cnt.items(), key=lambda t: -t[1])[:10]),
           hard_total=int(sum(pair_cnt.values())),
           params=dict(disp_mm=DISP, target_mm=TARGET, bands=NB))
print("STRUCT " + json.dumps(res, ensure_ascii=False))
for b in bands:
    print(f"BAND {b['band']} z={b['z_mm']} nv={b['verts']:5d} ring={b['ring_mm']} "
          f"need={b['need_band_mm']} bandH={b['band_h_mm']} fits={b['fits']} hard={b['hard_edges']} {b['hard_top']}")
if OUT:
    Path(OUT).parent.mkdir(parents=True, exist_ok=True)
    Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
