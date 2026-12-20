# -*- coding: utf-8 -*-
"""voxel_bind.py — 体素带测地权重（GVB-lite），用于「换权重算法」的 A/B

做法（故意最小化，只看能不能判优劣）：
  1. 全部网格并集 → 体素壳带（到表面 ≤ band 的格子算占用）；
  2. 每根 DEF 骨沿 head→tail 采样成种子格；
  3. 每个骨独立做 6 邻 BFS 得「体内步数」，乘格长得米制距离；
  4. 每顶点取最近的占用格，按 w = 1/(d+eps)^p 取前 N 骨归一化，写进顶点组。

用法：
  blender -b in.blend -P voxel_bind.py -- --out /tmp/voxelbind.blend --json r.json \
      [--voxel 0.01] [--band 1.2] [--pow 3] [--max-inf 4]
"""
import os, tempfile
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import bpy
from core.topo import dilate_mask as dilate  # noqa: E402
import json
import math
import sys
import time

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def argv_after_dd():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def kv(args):
    out, i = {}, 0
    while i < len(args):
        k = args[i]
        if k.startswith("--"):
            out[k[2:]] = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else "1"
            i += 2
        else:
            i += 1
    return out
def main():
    o = kv(argv_after_dd())
    step = float(o.get("voxel", "0.01"))
    band = float(o.get("band", "1.2")) * step
    power = float(o.get("pow", "3"))
    max_inf = int(o.get("max-inf", "4"))
    out_blend = o.get("out", os.path.join(tempfile.gettempdir(), "voxelbind.blend"))
    out_json = o.get("json", os.path.join(tempfile.gettempdir(), "voxelbind.json"))
    t_all = time.time()

    deps = bpy.context.evaluated_depsgraph_get()
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    arm = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
    deform = [b.name for b in arm.data.bones if b.use_deform]
    print(f"[vb] 网格 {len(meshes)} 件 / 骨 {len(deform)} 根（DEF 家族）")

    # ---- bbox ----
    lo = np.array([1e9, 1e9, 1e9]); hi = np.array([-1e9, -1e9, -1e9])
    for ob in meshes:
        for v in ob.data.vertices:
            p = np.array(tuple(ob.matrix_world @ v.co))
            lo = np.minimum(lo, p); hi = np.maximum(hi, p)
    lo -= 2 * step; hi += 2 * step
    shape = tuple(int(math.ceil((hi[i] - lo[i]) / step)) + 1 for i in range(3))
    print(f"[vb] bbox {np.round(hi-lo,2)} → 体素 {shape} （{np.prod(shape)/1e6:.2f} M）")

    # ---- 占用（壳带）----
    occ = np.zeros(shape, dtype=bool)
    t0 = time.time()
    for ob in meshes:
        bvh = BVHTree.FromObject(ob, deps)
        # 只在网格自己的 bbox 内扫，省时间
        mn = np.array([1e9]*3); mx = np.array([-1e9]*3)
        for v in ob.data.vertices:
            p = np.array(tuple(ob.matrix_world @ v.co))
            mn = np.minimum(mn, p); mx = np.maximum(mx, p)
        r = [(max(0, int((mn[i] - band - lo[i]) / step)), min(shape[i]-1, int((mx[i] + band - lo[i]) / step) + 1)) for i in range(3)]
        for i in range(r[0][0], r[0][1]):
            for j in range(r[1][0], r[1][1]):
                for k in range(r[2][0], r[2][1]):
                    pt = Vector((lo[0] + i*step, lo[1] + j*step, lo[2] + k*step))
                    if bvh.find_nearest(pt, band)[0] is not None:
                        occ[i, j, k] = True
    print(f"[vb] 占用 {occ.sum()} 格（{occ.sum()/occ.size:.1%}） {time.time()-t0:.1f}s")

    # ---- 每骨种子 + BFS ----
    INF = np.int16(30000)
    dist_fields = {}
    t0 = time.time()
    for bn in deform:
        b = arm.data.bones.get(bn)
        if b is None:
            continue
        h = arm.matrix_world @ b.head_local
        t = arm.matrix_world @ b.tail_local
        seg = (t - h).length or 1e-6
        n = max(2, int(seg / step) + 1)
        seeds = []
        for s in range(n):
            p = h + (t - h) * (s / (n - 1))
            idx = tuple(int(round((p[i] - lo[i]) / step)) for i in range(3))
            # 骨心不一定在壳带里：就近取 1 格内的占用格
            if all(0 <= idx[i] < shape[i] for i in range(3)):
                if occ[idx]:
                    seeds.append(idx)
                else:
                    best, bd = None, 1e9
                    for di in (-1, 0, 1):
                        for dj in (-1, 0, 1):
                            for dk in (-1, 0, 1):
                                c = (idx[0]+di, idx[1]+dj, idx[2]+dk)
                                if all(0 <= c[i] < shape[i] for i in range(3)) and occ[c]:
                                    q = di*di + dj*dj + dk*dk
                                    if q < bd:
                                        best, bd = c, q
                    if best:
                        seeds.append(best)
        if not seeds:
            continue
        d = np.full(shape, INF, dtype=np.int16)
        front = np.zeros(shape, dtype=bool)
        for s in seeds:
            d[s] = 0
            front[s] = True
        cur = 0
        while front.any() and cur < 30000:
            cur += 1
            nxt = dilate(front) & occ & (d == INF)
            if not nxt.any():
                break
            d[nxt] = cur
            front = nxt
        dist_fields[bn] = d
    print(f"[vb] {len(dist_fields)} 根骨的距离场 {time.time()-t0:.1f}s")

    # ---- 顶点 → 权重 ----
    bones = list(dist_fields)
    D = np.stack([dist_fields[b] for b in bones]) if bones else None
    if D is None:
        print("[vb] 没有可用骨")
        return 1
    rows, cols = [], []
    for oi, ob in enumerate(meshes):
        mw = ob.matrix_world
        for vi, v in enumerate(ob.data.vertices):
            p = mw @ v.co
            idx = tuple(int(round((p[i] - lo[i]) / step)) for i in range(3))
            if not all(0 <= idx[i] < shape[i] for i in range(3)):
                continue
            cand = D[:, idx[0], idx[1], idx[2]].astype(np.float32)
            ok = np.isfinite(cand) & (cand < INF - 1)
            if not ok.any():
                # 最近占用格兜底（最多 2 格）
                best, bd = None, 1e9
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        for dk in (-1, 0, 1):
                            c = (idx[0]+di, idx[1]+dj, idx[2]+dk)
                            if all(0 <= c[i] < shape[i] for i in range(3)) and occ[c]:
                                q = di*di + dj*dj + dk*dk
                                if q < bd:
                                    best, bd = c, q
                if best is None:
                    continue
                cand = D[:, best[0], best[1], best[2]].astype(np.float32)
                ok = np.isfinite(cand) & (cand < INF - 1)
                if not ok.any():
                    continue
            k = min(max_inf, int(ok.sum()))
            sel = np.argsort(np.where(ok, cand, 1e9))[:k]
            rows.append((oi, vi))
            cols.append([(bones[s], float(cand[s] * step)) for s in sel])

    print(f"[vb] 有权顶点 {len(rows)} / 总 {sum(len(m.data.vertices) for m in meshes)}")

    # ---- 写顶点组（先清空同名的 DEF 组）----
    for bn in bones:
        for ob in meshes:
            g = ob.vertex_groups.get(bn)
            if g is None:
                g = ob.vertex_groups.new(name=bn)
    per_vert = {r: c for r, c in zip(rows, cols)}
    n_set = 0
    for oi, ob in enumerate(meshes):
        groups = {bn: ob.vertex_groups[bn] for bn in bones if bn in ob.vertex_groups}
        idxs = [vi for (o, vi) in per_vert if o == oi]
        for vi in idxs:
            cand = per_vert[(oi, vi)]
            w = [(bn, 1.0 / (d + 0.001) ** power) for bn, d in cand]
            tot = sum(x[1] for x in w) or 1.0
            for bn, x in w:
                groups[bn].add([vi], x / tot, "REPLACE")
            n_set += 1
    print(f"[vb] 写入 {n_set} 个顶点（≤{max_inf} 影响）")

    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    stat = {"voxel_m": step, "shape": list(shape), "occupied": int(occ.sum()),
            "bones": len(bones), "verts_written": n_set, "pow": power, "max_inf": max_inf,
            "blend": out_blend}
    write_json(out_json, stat, indent=2)
    print(f"[vb] → {out_blend}  （总 {time.time()-t_all:.1f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
