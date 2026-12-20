# -*- coding: utf-8 -*-
"""gvb_probe.py — 表面测地 vs 体素测地：同一颗种子，到同一批探针点的距离差多少

只算距离，不算权重：先用最小成本回答「体素测地能不能把长发和躯干分开」。
输出 JSON + 一张表，不做任何写盘改动。

用法：
  blender -b x.blend -P gvb_probe.py -- --bone DEF-upper_arm.L --voxel 0.01 --out r.json
"""
import os, tempfile
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import bpy, sys, json, math, heapq, time
import numpy as np
from mathutils.bvhtree import BVHTree


def argv_after_dd():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def kv(args):
    out = {}
    i = 0
    while i < len(args):
        k = args[i]
        if k.startswith("--"):
            v = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else "1"
            out[k[2:]] = v
            i += 2
        else:
            i += 1
    return out


def biggest_mesh():
    best, n = None, -1
    for o in bpy.data.objects:
        if o.type == "MESH" and len(o.data.vertices) > n:
            best, n = o, len(o.data.vertices)
    return best


def bone_head(name):
    for o in bpy.data.objects:
        if o.type == "ARMATURE":
            pb = o.pose.bones.get(name) or o.data.bones.get(name)
            if pb:
                return o.matrix_world @ pb.head
    return None


def surface_geodesic(me, seeds):
    """边图多源 Dijkstra（表面测地，欧氏边长）。"""
    n = len(me.vertices)
    adj = [[] for _ in range(n)]
    for e in me.edges:
        a, b = e.vertices
        w = (me.vertices[a].co - me.vertices[b].co).length
        adj[a].append((b, w))
        adj[b].append((a, w))
    dist = [float("inf")] * n
    pq = []
    for s in seeds:
        dist[s] = 0.0
        pq.append((0.0, s))
    heapq.heapify(pq)
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v] - 1e-12:
                dist[v] = nd
                heapq.heappush(pq, (nd, v))
    return dist


def voxel_inside(bvh, lo, hi, step):
    """体素中心在实体内 = +Z 射线交点按奇偶配对填充。返回 bool[nx,ny,nz] + 原点。"""
    from mathutils import Vector
    nx = int(math.ceil((hi[0] - lo[0]) / step)) + 1
    ny = int(math.ceil((hi[1] - lo[1]) / step)) + 1
    nz = int(math.ceil((hi[2] - lo[2]) / step)) + 1
    occ = np.zeros((nx, ny, nz), dtype=bool)
    d = Vector((0.0, 0.0, 1.0))
    for i in range(nx):
        x = lo[0] + i * step
        for j in range(ny):
            y = lo[1] + j * step
            zs = []
            z = lo[2] - step
            for _ in range(64):
                loc, nor, idx, dist = bvh.ray_cast(Vector((x, y, z)), d)
                if loc is None:
                    break
                zs.append(loc.z)
                z = loc.z + step * 0.01
            zs.sort()
            for a, b in zip(zs[0::2], zs[1::2]):
                k0 = max(0, int(math.ceil((a - lo[2]) / step)))
                k1 = min(nz - 1, int(math.floor((b - lo[2]) / step)))
                if k1 >= k0:
                    occ[i, j, k0:k1 + 1] = True
    return occ, (lo[0], lo[1], lo[2]), (nx, ny, nz)


def mathutils_vector(x, y, z):
    from mathutils import Vector
    return Vector((x, y, z))


def main():
    a = kv(argv_after_dd())
    bone = a.get("bone", "DEF-upper_arm.L")
    step = float(a.get("voxel", "0.01"))
    out = a.get("out", os.path.join(tempfile.gettempdir(), "gvb_probe.json"))

    ob = biggest_mesh()
    me = ob.data
    mw = ob.matrix_world
    print(f"[gvb] 网格 {ob.name} 顶点={len(me.vertices)} 面={len(me.polygons)}")

    # 世界坐标点云
    co = np.array([tuple(mw @ v.co) for v in me.vertices])
    lo, hi = co.min(axis=0) - step, co.max(axis=0) + step

    # 种子：离骨 head 最近的 1% 顶点
    bh = bone_head(bone)
    if bh is None:
        print(f"[gvb] 找不到骨 {bone}")
        return 1
    d2 = ((co - np.array(tuple(bh))) ** 2).sum(axis=1)
    k = max(1, len(d2) // 100)
    seeds = list(np.argsort(d2)[:k])
    print(f"[gvb] 骨 {bone} head={tuple(round(x,3) for x in bh)} 种子 {k} 个顶点")

    sd = surface_geodesic(me, seeds)

    # 探针：长发尖、胸口、袖口（按 bbox 相对位置挑，不依赖件名）
    def nearest(p):
        return int(((co - np.array(p)) ** 2).sum(axis=1).argmin())
    probes = {
        "顶部(发尖)": nearest((co[:, 0].mean(), co[:, 1].mean(), hi[2] - 2 * step)),
        "胸口": nearest((co[:, 0].mean(), co[:, 1].min() + 0.02, lo[2] + 0.55 * (hi[2] - lo[2]))),
        "最低点(脚/裙摆)": nearest((co[:, 0].mean(), co[:, 1].mean(), lo[2] + 2 * step)),
    }

    # 体素测地：占用格 + 6 邻 BFS（单位步长 1 格 = step 米）
    t0 = time.time()
    bvh = BVHTree.FromObject(ob, bpy.context.evaluated_depsgraph_get())
    t0 = time.time()
    nx = int(math.ceil((hi[0] - lo[0]) / step)) + 1
    ny = int(math.ceil((hi[1] - lo[1]) / step)) + 1
    nz = int(math.ceil((hi[2] - lo[2]) / step)) + 1
    from mathutils import Vector
    occ = np.zeros((nx, ny, nz), dtype=bool)
    band = 1.2 * step          # 壳带厚度：薄壳件用「离表面多近」判占用，不用奇偶
    nfill = 0
    for i in range(nx):
        x = lo[0] + i * step
        for j in range(ny):
            y = lo[1] + j * step
            for kk in range(nz):
                pt = Vector((x, y, lo[2] + kk * step))
                loc, nor, idx, d = bvh.find_nearest(pt, band)
                if loc is not None:
                    occ[i, j, kk] = True
                    nfill += 1
    origin = (lo[0], lo[1], lo[2])
    shape = (nx, ny, nz)
    print(f"[gvb] 体素 {occ.shape} 壳带占用 {nfill} ({nfill/occ.size:.1%}) 耗时 {time.time()-t0:.1f}s")

    def v_index(p):
        return tuple(int(round((p[i] - origin[i]) / step)) for i in range(3))

    INF = 1 << 30
    vd = np.full(shape, INF, dtype=np.int32)
    from collections import deque
    q = deque()
    def nearest_occ(p):
        best, bd = None, 1e9
        for di in range(-3, 4):
            for dj in range(-3, 4):
                for dk in range(-3, 4):
                    c = (int(round((p[0]-origin[0])/step))+di, int(round((p[1]-origin[1])/step))+dj, int(round((p[2]-origin[2])/step))+dk)
                    if all(0 <= c[i] < shape[i] for i in range(3)) and occ[c]:
                        q = ((c[0]-int(round((p[0]-origin[0])/step)))**2+(c[1]-int(round((p[1]-origin[1])/step)))**2+(c[2]-int(round((p[2]-origin[2])/step)))**2)
                        if q < bd:
                            best, bd = c, q
        return best

    for s in seeds:
        idx = v_index(tuple(co[s]))
        if not (all(0 <= idx[i] < shape[i] for i in range(3)) and occ[idx]):
            idx = nearest_occ(tuple(co[s]))
        if idx and vd[idx] == INF:
            vd[idx] = 0
            q.append(idx)
    nx, ny, nz = shape
    while q:
        i, j, kk = q.popleft()
        dcur = vd[i, j, kk] + 1
        for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            a1, b1, c1 = i + di, j + dj, kk + dk
            if 0 <= a1 < nx and 0 <= b1 < ny and 0 <= c1 < nz and occ[a1, b1, c1] and vd[a1, b1, c1] > dcur:
                vd[a1, b1, c1] = dcur
                q.append((a1, b1, c1))

    rows = []
    for name, v in probes.items():
        idx = v_index(tuple(co[v]))
        vdist = vd[idx] * step if all(0 <= idx[i] < shape[i] for i in range(3)) else -1
        rows.append({"probe": name, "vertex": int(v),
                     "surface_mm": round(sd[v] * 1000, 1) if sd[v] < 1e9 else None,
                     "voxel_mm": round(float(vdist) * 1000, 1) if vdist >= 0 else None})

    print("\n探针            表面测地(mm)   体素测地(mm)   比值")
    for r in rows:
        ratio = (r["surface_mm"] / r["voxel_mm"]) if r["surface_mm"] and r["voxel_mm"] else None
        print(f"{r['probe']:<14} {str(r['surface_mm']):>12} {str(r['voxel_mm']):>13} "
              f"{('%.2fx' % ratio) if ratio else '-':>8}")

    res = {"mesh": ob.name, "verts": len(me.vertices), "bone": bone, "voxel_m": step,
           "voxel_shape": list(shape), "occupied": int(occ.sum()), "probes": rows}
    write_json(out, res, indent=2)
    print(f"\n[gvb] → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
