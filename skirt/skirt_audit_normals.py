"""法线异常定位：区分「几何真的翻了」与「法线计算不稳定」。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_audit_normals.py -- <tag> [OBJ...]

对每帧计算（世界空间，仅裙件）：
  face area (mm²)        每个三角面面积
  face flip              面法线与上一帧夹角 >90° 的面数
  geo_v delta            顶点法线（面积加权面法线合成）相邻帧最大夹角
  bld_v delta            Blender 顶点法线（me.vertices.normal）相邻帧最大夹角

判据：
  geo/bld 同步大角 + 面积极小  -> 退化面导致法线不稳（数值问题）
  geo/bld 同步大角 + 面积正常  -> 真实折叠/翻面（几何问题）
  仅 bld 大角                  -> 法线计算/平滑组问题（着色问题）
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
import json
import sys

import bpy
import numpy as np

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TAG = ARGS[0]
OBJS = ARGS[1:] or [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
FR = list(range(1, 61))
AREAMIN = 1e-4  # mm²，低于此视为退化


def frame(f):
    bpy.context.scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for n in OBJS:
        ob = bpy.data.objects[n]
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        M = np.array(mw.to_3x3())
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3) @ M.T + np.array(mw.translation)
        vn = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("normal", vn)
        vn = vn.reshape(-1, 3) @ M.T
        # 三角化取面
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get("vertices", tri)
        tri = tri.reshape(-1, 3)
        p0, p1, p2 = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
        cr = np.cross(p1 - p0, p2 - p0)
        area = np.linalg.norm(cr, axis=1) * 0.5 * 1e6  # mm²
        fn = cr / (np.linalg.norm(cr, axis=1, keepdims=True) + 1e-12)
        # 面积加权几何顶点法线
        gv = np.zeros_like(co)
        for k in range(3):
            np.add.at(gv, tri[:, k], fn * area[:, None])
        gv /= (np.linalg.norm(gv, axis=1, keepdims=True) + 1e-12)
        out[n] = dict(co=co, vn=vn, gv=gv, area=area, fn=fn, tri=tri)
        ev.to_mesh_clear()
    return out


def ang(a, b):
    a = a / (np.linalg.norm(a, axis=-1, keepdims=True) + 1e-12)
    b = b / (np.linalg.norm(b, axis=-1, keepdims=True) + 1e-12)
    return np.degrees(np.arccos(np.clip((a * b).sum(-1), -1, 1)))


seq = {f: frame(f) for f in FR}
rows = []
worst = None
for i, f in enumerate(FR):
    if i == 0:
        rows.append({"f": f, "areamin": None, "ndeg": None, "faceflip": None, "geod": 0.0, "bld": 0.0})
        continue
    am, nd, ff, gd, bd = 9e9, 0, 0, 0.0, 0.0
    for n in OBJS:
        a, b = seq[FR[i - 1]][n], seq[f][n]
        am = min(am, float(a["area"].min()))
        nd += int((a["area"] < AREAMIN).sum())
        ff += int((ang(a["fn"], b["fn"]) > 90).sum())
        g = float(ang(a["gv"], b["gv"]).max())
        v = float(ang(a["vn"], b["vn"]).max())
        if g > gd:
            vi = int(ang(a["gv"], b["gv"]).argmax())
            gd = g
            worst = {"f": f, "obj": n, "v": vi, "geo_delta": g}
        bd = max(bd, v)
    rows.append({"f": f, "areamin": round(am, 6), "ndeg": nd, "faceflip": ff, "geod": round(gd, 2), "bld": round(bd, 2)})

write_json("normals_%s.json" % TAG, {"rows": rows, "worst": worst}, indent=1, ensure_ascii=True)
print("NRM", TAG)
for r in rows:
    if r["f"] and 24 <= r["f"] <= 36:
        print("NRMF f%02d areamin=%.6f ndeg=%d faceflip=%d geo=%.1f bld=%.1f"
              % (r["f"], r["areamin"], r["ndeg"], r["faceflip"], r["geod"], r["bld"]))
print("NRM_WORST", worst)

# 异常顶点的局部细节：面积 / 一环面 / 权重
if worst:
    n, vi, f0 = worst["obj"], worst["v"], worst["f"]
    ob = bpy.data.objects[n]
    print("NRM_DETAIL obj", n, "v", vi, "frame", f0)
    for f in range(max(1, f0 - 2), min(61, f0 + 2)):
        d = seq[f][n]
        nb = d["tri"][np.any(d["tri"] == vi, axis=1)]
        ar = d["area"][np.any(d["tri"] == vi, axis=1)]
        print("NRMD f%02d nface=%d area_min=%.6f area_max=%.6f gv=%s"
              % (f, len(nb), ar.min(), ar.max(), np.round(d["gv"][vi], 3)))
    for g in ob.data.vertices[vi].groups:
        print("NRMDW", ob.vertex_groups[g.group].name, round(g.weight, 4))
