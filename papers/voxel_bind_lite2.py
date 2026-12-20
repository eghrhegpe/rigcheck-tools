# -*- coding: utf-8 -*-
"""voxel_bind_lite2.py — 体素带测地权重 v2：「按件各自体素」（先切开再体素）

与 v1 的差别只有一条，但它是上一轮失败的根因：
  v1 把 50 件网格**并集**成一个体素体积 → 头壳、裙摆、袖子被同一个 BFS 连起来，
       手臂骨的距离场直接穿缝爬到头顶（skin 16.99×）。
  v2 每件**各自**一个小体素网格、各自 BFS → 跨件的缝不再参与传播，
       等价于「先切开、再体素」（用户已明确不拆连通件，所以只在已经分开的对象之间生效）。

另外把骨种子搜索半径参数化（v1 固定 1 格，导致 34/73 根骨没种子）。

用法：
  blender -b in.blend -P voxel_bind_lite2.py -- --out /tmp/vb2.blend --json r.json \
      [--voxel 0.01] [--band 1.2] [--pow 3] [--max-inf 4] [--seed-radius 2]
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
def field(seed_mask, occ, shape):
    INF = np.int16(30000)
    d = np.full(shape, INF, dtype=np.int16)
    d[seed_mask] = 0
    front = seed_mask & occ
    if not front.any():
        return None
    cur = 0
    while front.any() and cur < 30000:
        cur += 1
        nxt = dilate(front) & occ & (d == INF)
        if not nxt.any():
            break
        d[nxt] = cur
        front = nxt
    return d


def main():
    o = kv(argv_after_dd())
    step = float(o.get("voxel", "0.01"))
    band = float(o.get("band", "1.2")) * step
    power = float(o.get("pow", "3"))
    max_inf = int(o.get("max-inf", "4"))
    srad = int(o.get("seed-radius", "2"))
    only_under = float(o.get("only-under", "0"))   # >0 = 只补权重和低于此值的顶点（保留现有 heat）
    out_blend = o.get("out", os.path.join(tempfile.gettempdir(), "vb2.blend"))
    out_json = o.get("json", os.path.join(tempfile.gettempdir(), "vb2.json"))
    t_all = time.time()

    deps = bpy.context.evaluated_depsgraph_get()
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    arm = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
    deform = [b.name for b in arm.data.bones if b.use_deform]
    segs = {}
    for bn in deform:
        b = arm.data.bones.get(bn)
        if b:
            segs[bn] = (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
    print(f"[vb2] 件 {len(meshes)} / 骨 {len(deform)} / 按件各自体素（band={band*1000:.0f}mm, seed_r={srad}）")

    n_vert = n_set = 0
    per_obj = []
    for ob in meshes:
        co = np.array([tuple(ob.matrix_world @ v.co) for v in ob.data.vertices])
        if len(co) == 0:
            continue
        lo = co.min(axis=0) - (band + srad * step)
        hi = co.max(axis=0) + (band + srad * step)
        shape = tuple(int(math.ceil((hi[i] - lo[i]) / step)) + 1 for i in range(3))
        if min(shape) < 1:
            continue
        # 该件的壳带占用
        bvh = BVHTree.FromObject(ob, deps)
        occ = np.zeros(shape, dtype=bool)
        gi, gj, gk = np.meshgrid(np.arange(shape[0]), np.arange(shape[1]), np.arange(shape[2]), indexing="ij")
        # 只扫 bbox 内全网格（件小，直接全扫）
        for i in range(shape[0]):
            x = lo[0] + i * step
            for j in range(shape[1]):
                y = lo[1] + j * step
                for k in range(shape[2]):
                    if bvh.find_nearest(Vector((x, y, lo[2] + k * step)), band)[0] is not None:
                        occ[i, j, k] = True
        if not occ.any():
            continue
        # 每骨种子（沿骨段采样，半径 srad 格内找占用）
        fields, names = [], []
        for bn, (h, t) in segs.items():
            sm = np.zeros(shape, dtype=bool)
            L = (t - h).length or 1e-6
            n = max(2, int(L / step) + 1)
            for s in range(n):
                p = h + (t - h) * (s / (n - 1))
                idx = [int(round((p[i] - lo[i]) / step)) for i in range(3)]
                found = False
                for di in range(-srad, srad + 1):
                    for dj in range(-srad, srad + 1):
                        for dk in range(-srad, srad + 1):
                            c = (idx[0] + di, idx[1] + dj, idx[2] + dk)
                            if all(0 <= c[i] < shape[i] for i in range(3)) and occ[c]:
                                sm[c] = True
                                found = True
                                break
                        if found:
                            break
                    if found:
                        break
            if not sm.any():
                continue
            fd = field(sm, occ, shape)
            if fd is not None:
                fields.append(fd)
                names.append(bn)
        if not fields:
            continue
        D = np.stack(fields)
        Dm = D.astype(np.float32) * step
        # 顶点 → 权重
        # 现有权重和（只补模式用）
        cur_sum = np.zeros(len(ob.data.vertices), dtype=np.float32)
        if only_under > 0:
            for g in ob.vertex_groups:
                for vi in range(len(ob.data.vertices)):
                    try:
                        cur_sum[vi] += g.weight(vi)
                    except RuntimeError:
                        pass
        for ob2 in [ob]:
            groups = {}
            wrote = 0
            for vi, v in enumerate(ob.data.vertices):
                if only_under > 0 and cur_sum[vi] >= only_under:
                    continue
                p = ob.matrix_world @ v.co
                idx = [int(round((p[i] - lo[i]) / step)) for i in range(3)]
                if not all(0 <= idx[i] < shape[i] for i in range(3)):
                    continue
                cand = Dm[:, idx[0], idx[1], idx[2]]
                ok = cand < (30000 * step)
                if not ok.any():
                    continue
                k = min(max_inf, int(ok.sum()))
                sel = np.argsort(np.where(ok, cand, 1e9))[:k]
                tot = 0.0
                pairs = []
                for s in sel:
                    w = 1.0 / (float(cand[s]) + 0.001) ** power
                    pairs.append((names[s], w))
                    tot += w
                for bn, w in pairs:
                    g = groups.get(bn)
                    if g is None:
                        g = ob2.vertex_groups.get(bn) or ob2.vertex_groups.new(name=bn)
                        groups[bn] = g
                    g.add([vi], w / (tot or 1.0), "REPLACE")
                wrote += 1
            n_vert += len(ob.data.vertices)
            n_set += wrote
            per_obj.append({"obj": ob.name, "verts": len(ob.data.vertices),
                            "written": wrote, "bones": len(names)})
        print(f"[vb2] {ob.name:<22} 顶点 {len(ob.data.vertices):>5} 写入 {per_obj[-1]['written']:>5} 骨 {len(names):>2} 体素 {shape}")

    print(f"[vb2] 合计顶点 {n_set}/{n_vert}，{time.time()-t_all:.1f}s")
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    stat = {"mode": "per-object", "only_under": only_under, "voxel_m": step, "band": band, "pow": power,
            "max_inf": max_inf, "seed_radius": srad, "verts_total": n_vert,
            "verts_written": n_set, "objects": per_obj, "blend": out_blend}
    write_json(out_json, stat, indent=2)
    print(f"[vb2] → {out_blend}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
