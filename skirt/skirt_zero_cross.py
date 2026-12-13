"""skirt_zero_cross.py — 穿零检查：面在动画里被压穿过零面积、绕向翻掉。

    blender -b <blend> --factory-startup -P skirt/skirt_zero_cross.py -- <tag> [--objs A,B] [--thr 0.12] [--step 0.5] [--out r.json]

为什么要有：`skirt_audit_normals` 报的是「顶点法线相邻帧夹角」，只能说明某一帧转得大，
分不清是整片刚性转动、还是面被压扁后穿过去。后者才是几何事件：面的绕向反了，
和它自己的 1 环邻面不再同向，再怎么平滑法线也盖不住。

判据（两个都成立才算 INVERTED，缺一只是 NEAR_ZERO）：
  1. 全程 `min_t cos(n_face(t), mean(n_1环邻面)(t)) < -0.3` —— 面与自己的邻面反目，
     这是「绕向反了」的直接证据；整条布带一起滚过去不会触发（邻面也一起转）。
  2. `min_t A(t)/A(rest) < thr` —— 面积塌到 rest 的一成上下，说明是「被压过去」而不是
     平顺地翻个身。两条都成立才是 INVERTED；只塌不反目另记 DEEP_NO_INVERT。

相对 rest 法线的点积只能测「转角过 90°」，不能充当穿零证据（docs 里那次误判就是这么来的）。

输出：一行 `ZERO|<tag>|...` 便于 grep；给 `--out` 时另写 JSON 明细。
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

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TAG = argv[0] if argv else "untitled"
OPTS = {"--objs": "tripo_part_7,tripo_part_4", "--thr": "0.12", "--step": "0.5", "--out": None}
i = 1
while i < len(argv):
    if argv[i] in OPTS:
        OPTS[argv[i]] = argv[i + 1]
        i += 2
    else:
        i += 1

OBJS = [x for x in (OPTS["--objs"] or "").split(",") if x]
THR = float(OPTS["--thr"])
STEP = float(OPTS["--step"])
OUT = OPTS["--out"]

sc = bpy.context.scene
F0, F1 = int(sc.frame_start), int(sc.frame_end)


def bail(msg, code=2):
    print("ZERO|%s|FAIL|%s" % (TAG, msg))
    raise SystemExit(code)


def snap(ob, f):
    sc.frame_set(int(f), subframe=f - int(f))
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    n = len(me.vertices)
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ np.array(mw.to_3x3()).T + np.array(mw.translation)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    tri = tri.reshape(-1, 3)
    ev.to_mesh_clear()
    p = co[tri]
    cr = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    a = np.linalg.norm(cr, axis=1) / 2.0
    nu = cr / (np.linalg.norm(cr, axis=1, keepdims=True) + 1e-18)
    return a, nu, tri


def adjacency(tri):
    """共享边连通：返回两条等长的配对索引（边两侧的面号）。"""
    edge = {}
    for fi, (x, y, z) in enumerate(tri):
        for u, v in ((x, y), (y, z), (z, x)):
            edge.setdefault((min(u, v), max(u, v)), []).append(fi)
    ea, eb = [], []
    for fs in edge.values():
        if len(fs) == 2:
            ea.append(fs[0])
            eb.append(fs[1])
    return np.array(ea, dtype=np.int64), np.array(eb, dtype=np.int64)


def neighbour_mean(nu, area, pair):
    """面积加权邻面平均法线（每个面一条，不含自己）。"""
    ea, eb = pair
    out = np.zeros_like(nu)
    np.add.at(out, ea, nu[eb] * area[eb][:, None])
    np.add.at(out, eb, nu[ea] * area[ea][:, None])
    return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-18)


report = {"tag": TAG, "thr": THR, "step": STEP, "objects": {}}
for name in OBJS:
    ob = bpy.data.objects.get(name)
    if ob is None:
        continue
    a0, n0, tri = snap(ob, float(F0))
    if len(tri) == 0:
        bail("NO_TRIANGLES:%s" % name)
    pair = adjacency(tri)
    frames = np.arange(float(F0), float(F1) + 1e-9, STEP)
    A, C = [], []
    for f in frames:
        a, nu, _ = snap(ob, f)
        if len(a) != len(a0):
            bail("TOPO_CHANGED:%s@f%s" % (name, f))
        mn = neighbour_mean(nu, a, pair)
        A.append(a)
        C.append((nu * mn).sum(1))          # 面与邻面平均法线的 cos（邻面无向，故同理）
    A = np.array(A)
    C = np.array(C)                          # (T, F)
    ratio = A / (a0[None, :] + 1e-18)
    # cos 用有符号面积加权平均才有意义：邻面平均法线本身是面积加权，
    # 若该面绕向反了，它与邻面平均的点积会接近 -1。
    min_cos = C.min(0)
    min_ratio = ratio.min(0)

    recs = []
    for fi in range(len(a0)):
        if a0[fi] <= 1e-12:
            continue
        if min_cos[fi] > -0.3:
            continue
        k = int(np.argmin(C[:, fi]))
        kr = int(np.argmin(ratio[:, fi]))
        recs.append({
            "face": fi,
            "frame_of_inversion": round(float(frames[k]), 2),
            "min_cos_self_neighbor": round(float(min_cos[fi]), 3),
            "trough_frame": round(float(frames[kr]), 2),
            "trough_ratio": round(float(min_ratio[fi]), 4),
            "trough_area_mm2": round(float(A[kr, fi] * 1e6), 3),
            "rest_mm2": round(float(a0[fi] * 1e6), 3),
        })

    deep = [r for r in recs if r["trough_ratio"] < THR]
    report["objects"][name] = {"tris": int(len(a0)), "inverted": recs, "deep_collapse": deep}
    print("ZERO|%s|%s|tris=%d|inverted=%d|deep_collapse=%d" % (
        TAG, name, len(a0), len(recs), len(deep)))
    for r in recs:
        print("ZERO|%s|%s|INVERTED face=%d @f%.2f min_cos=%.3f trough=f%.2f ratio=%.4f area=%.3fmm2" % (
            TAG, name, r["face"], r["frame_of_inversion"], r["min_cos_self_neighbor"],
            r["trough_frame"], r["trough_ratio"], r["trough_area_mm2"]))
    for r in deep:
        if r["min_cos_self_neighbor"] > -0.3:
            print("ZERO|%s|%s|DEEP_NO_INVERT face=%d trough=f%.2f ratio=%.4f" % (
                TAG, name, r["face"], r["trough_frame"], r["trough_ratio"]))

if OUT:
    with open(OUT, "w") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    print("ZERO|%s|WROTE|%s" % (TAG, OUT))
