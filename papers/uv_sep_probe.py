"""UV 分离度探针（只读）：拆件之后，各件在 UV 图上是不是各占一块。

G3 用「材质数 ≥3」来保证「换皮不用整件重做」。本线是单图集 + 智能 UV，材质数天生是 1，
这条判据在源上就不成立。真正决定「能不能按件换皮」的是**UV 岛分离度**：
各件的 UV 三角形在 [0,1]^2 里是否互不重叠，各占一块。

输出：
  per-part  每件 UV 占用格数、bbox
  overlap   两件 UV 互相压住的格数（>0 即无法独立重绘）
  verdict   OK（所有件两两不重叠）/ OVERLAP（列出压得最狠的几对）

用法：blender -b <blend> -P uv_sep_probe.py -- [--res 256] [--json out.json]
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import bpy, sys, json
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _arg(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


RES = int(_arg("--res", "256"))
OUT = _arg("--json", None)

arm_objs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arm_objs, key=lambda x: sum(
    len(m.data.vertices) for m in bpy.data.objects
    if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x for mm in m.modifiers))) if arm_objs else None
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and arm is not None and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]


def tri_mask(uv, res):
    """把一组三角形（uv: (n,3,2)）栅格化到 res×res 的 0/1 图。"""
    img = np.zeros((res, res), dtype=bool)
    for t in uv:
        p = t * (res - 1)
        x0, x1 = int(np.floor(p[:, 0].min())), int(np.ceil(p[:, 0].max()))
        y0, y1 = int(np.floor(p[:, 1].min())), int(np.ceil(p[:, 1].max()))
        if x1 < 0 or y1 < 0 or x0 >= res or y0 >= res:
            continue
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, res - 1), min(y1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        px, py = xs.ravel(), ys.ravel()
        a, b, c = p[0], p[1], p[2]
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / d
        l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / d
        l3 = 1.0 - l1 - l2
        inside = (l1 >= -1e-3) & (l2 >= -1e-3) & (l3 >= -1e-3)
        if inside.any():
            img[py[inside], px[inside]] = True
    return img


masks, info = {}, []
for o in meshes:
    me = o.data
    uvl = me.uv_layers.active
    if uvl is None or not len(me.loops):
        info.append((o.name, 0, None))
        continue
    uv = np.empty(len(me.loops) * 2, dtype=np.float32)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    lo = np.array([tuple(p.loop_indices) for p in me.polygons], dtype=object)
    tris = []
    for poly in me.polygons:
        li = list(poly.loop_indices)
        for k in range(1, len(li) - 1):
            tris.append((li[0], li[k], li[k + 1]))
    if not tris:
        info.append((o.name, 0, None))
        continue
    T = uv[np.array(tris)]                       # (n,3,2)
    m = tri_mask(T, RES)
    masks[o.name] = m
    ys, xs = np.nonzero(m)
    bbox = [round(float(xs.min()) / RES, 3), round(float(ys.min()) / RES, 3),
            round(float(xs.max()) / RES, 3), round(float(ys.max()) / RES, 3)] if len(xs) else None
    info.append((o.name, int(m.sum()), bbox))

print("[uv] 件数 %d｜栅格 %d×%d" % (len(info), RES, RES))
cov = sum(int(m.sum()) for m in masks.values())
allm = np.zeros((RES, RES), dtype=np.int32)
for m in masks.values():
    allm += m.astype(np.int32)
print("[uv] UV 占用合计 %d 格｜被 ≥2 件压住的格 %d（%.1f%%）"
      % (cov, int((allm > 1).sum()), 100.0 * (allm > 1).sum() / max(1, int((allm > 0).sum()))))

names = sorted(masks)
worst = []
for i in range(len(names)):
    for j in range(i + 1, len(names)):
        ov = int((masks[names[i]] & masks[names[j]]).sum())
        if ov:
            worst.append((ov, names[i], names[j]))
worst.sort(reverse=True)
for ov, a, b in worst[:6]:
    print("  overlap %4d 格  %s ↔ %s" % (ov, a, b))
print("[uv] 互相压住的件对 %d / %d" % (len(worst), len(names) * (len(names) - 1) // 2))
if cov == 0:
    # 没有 UV 数据时「零重叠」是空的，不能读成 OK（ver3h 实测：46 件全无 UV，会假绿）
    print("[uv] 判词 SKIP 无 UV 数据（%d 件里 0 件有有效 UV，重叠判定无意义）" % len(masks))
elif not worst:
    print("[uv] 判词 OK 各件 UV 独立")
else:
    print("[uv] 判词 OVERLAP 有件共用 UV 区域，无法按件重绘")

if OUT:
    write_json(OUT, {"parts": [{"name": n, "cells": c, "bbox": b} for n, c, b in info],
               "overlap_pairs": [{"a": a, "b": b, "cells": ov} for ov, a, b in worst],
               "res": RES}, indent=1)
