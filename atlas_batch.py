"""全库拆法体检（§二十.158）：逐件量 焊接/壳/碎屑/UV/焊死，写 jsonl。

每件只回答四个问题：
  1. 有没有 UV（没有 → M2 不可用，只剩 M0/M3）
  2. 焊接后唯一位置数 vs 顶点数（差值 = 导出复制顶点）
  3. 有效壳（≥10 顶点）与碎屑壳（<10 顶点）
  4. 有没有"跨中轴又伸到臂端"的壳（= 袖被焊在躯干上，M0 分不开）

用法:
  blender -b --factory-startup -P atlas_batch.py -- --list list.txt --out out.jsonl
"""
import bpy, sys, os, json
import numpy as np

A = _argv()
lst_p = A[A.index("--list") + 1]
out_p = A[A.index("--out") + 1]
skip = int(A[A.index("--skip") + 1]) if "--skip" in A else 0
uv_cap = int(A[A.index("--uv-cap") + 1]) if "--uv-cap" in A else 120000
no_isl = "--no-uv-islands" in A

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.uv_island import islands as uv_islands  # noqa
from core.topo import components  # noqa
from core.eval import rest_world_array  # noqa: E402  （唯一实现：core/eval.py）
from core.mesh_scan import mesh_edges  # noqa: E402

paths = [l.strip() for l in open(lst_p, encoding="utf-8") if l.strip()]
fh = open(out_p, "a", encoding="utf-8")
done = 0
for pi, p in enumerate(paths):
    if pi < skip:
        continue
    row = dict(file=os.path.relpath(p, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if p.lower().endswith(".glb") or p.lower().endswith(".gltf"):
            bpy.ops.import_scene.gltf(filepath=p)
        else:
            try:
                bpy.ops.wm.obj_import(filepath=p)
            except Exception:
                bpy.ops.import_scene.obj(filepath=p)
        objs = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
        if not objs:
            row["error"] = "NO_MESH"
            fh.write(json.dumps(row, ensure_ascii=False) + "\n"); fh.flush(); continue

        P, E, nis, uvlayers, polys = [], [], 0, 0, 0
        off = 0
        uv_rows = []
        for o in objs:
            me = o.data
            M = o.matrix_world
            P.append(rest_world_array(o))
            e = mesh_edges(me)
            if len(e):
                E.append(e + off)
            polys += len(me.polygons)
            uvlayers += len(me.uv_layers)
            if me.uv_layers and (no_isl or len(me.vertices) > uv_cap):
                uv_rows.append(dict(o=o.name, n=-1))
                nis = -1
            elif me.uv_layers and not no_isl:
                try:
                    uvl, fr = uv_islands(me, M)
                    nis += len(uvl)
                    uv_rows.append(dict(o=o.name, n=len(uvl),
                                        top=[(r["id"], r["n"], r["dmin"], r["dmax"]) for r in uvl[:3]]))
                except Exception as ex:
                    row["uv_error"] = str(ex)[:60]
            off += len(me.vertices)
        P = np.vstack(P)
        E = np.vstack(E) if E else np.zeros((0, 2), dtype=np.int64)
        n = len(P)

        # 轴
        spans = (P.max(0) - P.min(0))
        up = int(np.argmax(spans))
        lat = int([i for i in range(3) if i != up][int(np.argmax([spans[i] for i in range(3) if i != up]))])
        H = float(spans[up]); lo = float(P[:, up].min())
        clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2

        # 焊接
        # np.unique 代替 python 字典去重：50 万顶点时字典要几十秒
        Q = np.round(P / 1e-5).astype(np.int64)
        _, _idx, inv = np.unique(Q, axis=0, return_index=True, return_inverse=True)
        inv = inv.reshape(-1)
        weld = inv
        rep = inv
        Ew = np.stack([weld[E[:, 0]], weld[E[:, 1]]], 1) if len(E) else E
        n_u = int(inv.max() + 1)
        if len(E):
            lab_u, sz = components(n_u, Ew)
            lab = lab_u[inv]
        else:
            lab, sz = np.zeros(n, int), [n]
        valid = int(sum(1 for x in sz if x >= 10))
        debris = int(len(sz) - valid)   # 焊接后真实碎屑（<10 顶点的独立壳）
        d = np.abs(P[:, lat] - clat) / H
        welded = 0
        for c, s in enumerate(sz):
            if s < 200:
                continue
            m = lab == c
            if d[m].max() > 0.25 and d[m].min() < 0.05:
                welded += 1

        row.update(verts=n, polys=polys, objs=len(objs), H=round(H, 4),
                   uv=bool(uvlayers), uv_islands=int(nis),
                   uniq_pos=n_u, seam_dup=int(n - n_u),
                   shells=int(len(sz)), shells_valid=valid, debris=debris,
                   arm_maxd=round(float(d.max()), 4), welded_shells=welded,
                   max_shell_share=round(max(sz) / n_u, 4) if len(sz) else 0.0)
    except Exception as ex:
        row["error"] = "%s: %s" % (type(ex).__name__, str(ex)[:80])
    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    fh.flush()
    done += 1
    if done % 10 == 0:
        print("BATCH %d/%d" % (pi + 1, len(paths)))
print("BATCH end %d rows -> %s" % (done, out_p))
