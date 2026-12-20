# -*- coding: utf-8 -*-
"""四边面修补：智能网格 OBJ → 焊接 → 可见性缝 → 逐岛"圆盘检查"，
非圆盘的岛沿最远点路径补拓扑缝，直到该岛能展开；再统一密度归一 + 打包。

    /home/user/bpyenv/bin/python quad_seam.py --obj x.obj --out dir [--th 200] [--margin 0.0002]

读数（芳乃私服 v4，29,807 面 / 82.7% 四边面）：1,814 岛 / 占用 76.3% / 自重叠 544 格 /
    p95 1.69 / p99 2.69 / 未解面 4,979（17%）。对照 Tripo 智能UV 80.0% / 1.30 倍内、xatlas 56.7%。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core import cli
from core import topo
import json
import math
import os
import sys
from collections import deque

import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import uv_probe as up  # noqa: E402  （2026-12-20 下沉 core）
from rigcheck_util import write_json  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
arg = cli.opt_in(argv)

obj_path = arg("--obj")
outdir = arg("--out", "quad_out")
TH = int(arg("--th", "200"))
MARGIN = float(arg("--margin", "0.0002"))
MAX_CUT = int(arg("--maxcut", "4"))
os.makedirs(outdir, exist_ok=True)
name = os.path.splitext(os.path.basename(obj_path))[0]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=os.path.abspath(obj_path))
ob = [o for o in bpy.context.scene.objects if o.type == "MESH" and len(o.data.polygons)][0]
for o in bpy.context.scene.objects:
    o.select_set(False)
ob.select_set(True)
bpy.context.view_layer.objects.active = ob
me = ob.data

bm = bmesh.new(); bm.from_mesh(me)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
bm.to_mesh(me); bm.free(); me.update()
while me.uv_layers:
    me.uv_layers.remove(me.uv_layers[0])
me.uv_layers.new(name="UVMap")
bpy.context.scene.tool_settings.use_uv_select_sync = True
print(f"IN verts={len(me.vertices)} faces={len(me.polygons)} "
      f"quad={sum(1 for p in me.polygons if len(p.vertices)==4)/len(me.polygons):.2f}")

V = [v.co[:] for v in me.vertices]
P = [list(p.vertices) for p in me.polygons]
bvh = BVHTree.FromPolygons(V, P, all_triangles=False)
lo, hi = np.array(V).min(0), np.array(V).max(0)
ctr, H = (lo + hi) / 2, float((hi - lo)[2])
views = []
for i in range(6):
    az = 2 * math.pi * i / 6
    for el in (math.radians(12), math.radians(-15)):
        r = H * 2.2
        views.append(Vector((ctr[0] + r * math.cos(az) * math.cos(el),
                             ctr[1] + r * math.sin(az) * math.cos(el),
                             ctr[2] + r * math.sin(el))))


def visible(c):
    p = Vector(c)
    for vp in views:
        d = vp - p; L = d.length
        if bvh.ray_cast(p + d.normalized() * 1e-3, d.normalized(), L * 0.999)[0] is None:
            return True
    return False


fv = np.array([visible(p.center[:]) for p in me.polygons])
edge_key_to_idx = {tuple(sorted(e.vertices)): e.index for e in me.edges}
e2f = {}
for p in me.polygons:
    vs = list(p.vertices)
    for k in range(len(vs)):
        e2f.setdefault(tuple(sorted((vs[k], vs[(k + 1) % len(vs)]))), []).append(p.index)

uf_f = topo.UnionFind(len(me.polygons))

hid = [int(x) for x in np.where(~fv)[0]]
hs = set(hid)
for (_a, _b), fs in e2f.items():
    if len(fs) == 2 and fs[0] in hs and fs[1] in hs:
        uf_f.union(fs[0], fs[1])
groups = {}
for f in hid:
    groups.setdefault(uf_f.find(f), []).append(f)
big = {r for r, g in groups.items() if len(g) >= TH}
if not big and groups:
    big = {max(groups, key=lambda r: len(groups[r]))}
mk = 0
seam = set()
for (a, b), fs in e2f.items():
    if len(fs) != 2:
        continue
    f0, f1 = fs
    if ((not fv[f0]) and uf_f.find(f0) in big) != ((not fv[f1]) and uf_f.find(f1) in big):
        e = edge_key_to_idx.get(tuple(sorted((a, b))))
        if e is not None:
            me.edges[e].use_seam = True
            seam.add(tuple(sorted((a, b))))
            mk += 1
print(f"SEAMS visibility={mk}")

# 岛的划分（不跨缝）
uf_i = topo.UnionFind(len(me.polygons))
for key, fs in e2f.items():
    if len(fs) == 2 and key not in seam:
        uf_i.union(fs[0], fs[1])
isl = {}
for p in me.polygons:
    isl.setdefault(uf_i.find(p.index), []).append(p.index)
print(f"ISLANDS {len(isl)} sizes_top={sorted((len(v) for v in isl.values()), reverse=True)[:6]}")


def uv_areas(uv, faces):
    out = np.zeros(len(faces))
    for k, fi in enumerate(faces):
        li = list(me.polygons[fi].loop_indices)
        s = 0.0
        for j in range(1, len(li) - 1):
            s += abs((uv[li[j]][0] - uv[li[0]][0]) * (uv[li[j + 1]][1] - uv[li[0]][1])
                     - (uv[li[j + 1]][0] - uv[li[0]][0]) * (uv[li[j]][1] - uv[li[0]][1])) / 2
        out[k] = s
    return out


def select_only(faces):
    bpy.ops.object.mode_set(mode="OBJECT")
    for p in me.polygons:
        p.select = False
    for i in faces:
        me.polygons[i].select = True
    bpy.ops.object.mode_set(mode="EDIT")


def unwrap_selected():
    bpy.ops.uv.unwrap(method="MINIMUM_STRETCH", margin=0.001, iterations=20)


def add_cut(faces):
    """岛内沿最远点最短路径补一条缝；返回切了几条边。"""
    fset = set(faces)
    vset = set()
    for fi in faces:
        vset.update(me.polygons[fi].vertices)
    adj = {v: [] for v in vset}
    for key, fs in e2f.items():
        if len(fs) == 2 and fs[0] in fset and fs[1] in fset and key not in seam:
            a, b = key
            adj[a].append(b); adj[b].append(a)
    # 边界点
    bnd = [v for v in vset
           if any(len(e2f.get(k, [])) == 1 for k in
                  [tuple(sorted((v, w))) for w in adj[v]])]
    def bfs(src):
        dist = {src: 0}; par = {src: None}; q = deque([src])
        while q:
            u = q.popleft()
            for w in adj[u]:
                if w not in dist:
                    dist[w] = dist[u] + 1; par[w] = u; q.append(w)
        return dist, par
    src = bnd[0] if bnd else faces and next(iter(vset))
    d1, _ = bfs(src)
    far = max(d1, key=d1.get)
    d2, par = bfs(far)
    tgt = max(d2, key=d2.get)
    if bnd:
        # 有边界时优先：从边界点走到最远点
        tgt = far if far != src else tgt
    path = []
    cur = tgt
    while cur is not None and cur != far:
        path.append(tuple(sorted((cur, par[cur]))))
        cur = par[cur]
    n = 0
    for key in path:
        idx = edge_key_to_idx.get(key)
        if idx is not None and key not in seam:
            me.edges[idx].use_seam = True; seam.add(key); n += 1
    return n


bpy.ops.object.select_all(action="DESELECT")
ob.select_set(True); bpy.context.view_layer.objects.active = ob

stats = {"islands": len(isl), "cut_islands": 0, "cuts": 0, "fallback_islands": 0,
         "bad_faces_after": 0}
for root, faces in sorted(isl.items(), key=lambda kv: -len(kv[1])):
    if len(faces) < 4:
        continue
    ok = False
    for attempt in range(MAX_CUT + 1):
        select_only(faces)
        unwrap_selected()
        bpy.ops.object.mode_set(mode="OBJECT")
        a2 = uv_areas(up._loop_uv(me), faces)
        if (a2 < 1e-13).sum() == 0:
            ok = True
            break
        if attempt == MAX_CUT:
            break
        n = add_cut(faces)
        stats["cuts"] += n
        if n == 0:
            break
    if not ok:
        select_only(faces)
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.0, area_weight=0.0,
                                 correct_aspect=True, scale_to_bounds=False)
        bpy.ops.object.mode_set(mode="OBJECT")
        stats["fallback_islands"] += 1
    else:
        stats["cut_islands"] += 1

uv = up._loop_uv(me)
A2 = uv_areas(uv, list(range(len(me.polygons))))
stats["bad_faces_after"] = int((A2 < 1e-13).sum())
print(f"REPAIR islands={stats['islands']} cut_islands={stats['cut_islands']} "
      f"cuts={stats['cuts']} fallback={stats['fallback_islands']} bad_after={stats['bad_faces_after']}")

bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.uv.select_all(action="SELECT")
bpy.ops.uv.average_islands_scale()
bpy.ops.uv.pack_islands(rotate=True, shape_method="CONCAVE",
                        margin_method="SCALED", margin=MARGIN)
bpy.ops.object.mode_set(mode="OBJECT")

# 量：岛 / 占用 / 自重叠 / 密度
uv = up._loop_uv(me)
islands = up._islands(me, uv)
A3 = np.array([p.area for p in me.polygons])
A2 = uv_areas(uv, list(range(len(me.polygons))))
m = (A3 > 1e-12) & (A2 > 1e-12)
r = (A2[m] / A3[m]) ** 0.5
r = r / np.median(r)
p95, p99 = [round(float(x), 2) for x in np.percentile(r, [95, 99])]
n = 512
occ = np.zeros((n, n), dtype=np.int16)
for p in me.polygons:
    li = list(p.loop_indices)
    for j in range(1, len(li) - 1):
        tri = np.array([uv[li[0]], uv[li[j]], uv[li[j + 1]]])
        x, y = tri[:, 0] * (n - 1), tri[:, 1] * (n - 1)
        ar = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
        if abs(ar) < 1e-9:
            continue
        x0, x1 = max(0, int(np.floor(x.min()))), min(n - 1, int(np.ceil(x.max())))
        y0, y1 = max(0, int(np.floor(y.min()))), min(n - 1, int(np.ceil(y.max())))
        if x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        w0 = ((x[1] - gx) * (y[2] - gy) - (x[2] - gx) * (y[1] - gy)) / ar
        w1 = ((x[2] - gx) * (y[0] - gy) - (x[0] - gx) * (y[2] - gy)) / ar
        w2 = 1 - w0 - w1
        hit = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        occ[gy[hit], gx[hit]] += 1
cov = float((occ > 0).mean()); ov = int((occ >= 2).sum())
print(f"RESULT islands={islands} cover={cov*100:.1f}% overlap={ov} p95={p95} p99={p99}")

blend = os.path.join(outdir, f"{name}_repaired.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend)
write_json(os.path.join(outdir, f'{name}_repair.json'), {**stats, 'islands_final': int(islands), 'cover': round(cov, 4), 'overlap': ov, 'p95': p95, 'p99': p99}, indent=1)
print("BLEND", blend)
