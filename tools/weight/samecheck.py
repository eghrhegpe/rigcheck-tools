"""samecheck.py — 「同件检测」：新 OBJ 生成源 vs 主指针 GLB 是否同一网格。

背景（2026-12-02 统一格式批）：六包新 Tripo PBR OBJ 入库后，分流「只换贴图 attach_mat」
vs「必须重绑」的判据不是文件名而是几何同件性。方法沿用莲零重绑实测
（`永不枯萎的世界与终焉之花-莲/.work/bind_tripo/pbr_20261202/xfer_weights.py`）：
三角面数 + 去重顶点数 + 外框逐维 → 轴差四候选（0/Z90/Z180/Z-90）最近点命中择优
（AGENTS「朝向别靠眼睛」，命中口径 ≤10mm）。

口径注意：
  - 顶点数一律按**去重坐标**比（OBJ 带 UV 拆分、GLB 逐材质拆 prim，raw 计数不可跨格式比）；
  - 面数按三角化后计数（OBJ 四边面 2 三角）；
  - verdict=same 需 面数比≥0.99 且 最优候选正反向命中均值≥0.95。

用法（cwd 主仓根）：
    blender -b --factory-startup --python _rigcheck/samecheck.py -- \
        --obj <新件.obj> --glb <指针.glb> --out <读数.json> [--tag 名] [--maxdist 0.010]
"""
import json
import sys
from collections import Counter

import bpy
from mathutils import kdtree
from mathutils import Matrix
import os
if os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.geom import build_kdtree  # noqa: E402

argv = _argv()


def flag(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


OBJ = flag("--obj")
GLB = flag("--glb")
OUT = flag("--out")
TAG = flag("--tag") or "samecheck"
MAXDIST = float(flag("--maxdist", "0.010"))

if not OBJ or not GLB:
    print("SAMECHECK|usage: --obj x.obj --glb y.glb --out z.json")
    sys.exit(2)


def collect_points(kind, path):
    """导入一个文件，返回 (去重点列, raw顶点数, 三角面数, 外框跨度)。

    只取**面数最大件**：交付 GLB 里实测混有 ~1.9×2×2 的公共杂几何（五件 bbox 一字不差），
    全收会污染外框与反向命中（riglib.pick_biggest_mesh 同口径）。
    """
    before = set(bpy.data.objects)
    if kind == "obj":
        bpy.ops.wm.obj_import(filepath=path)
    else:
        bpy.ops.import_scene.gltf(filepath=path)
    fresh = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    if not fresh:
        return [], 0, 0, [0.0, 0.0, 0.0]
    fresh = [max(fresh, key=lambda o: len(o.data.polygons))]
    ob = fresh[0]
    mw = ob.matrix_world
    me = ob.data
    pts, raw, tris = [], len(me.vertices), 0
    mn = [1e18] * 3
    mx = [-1e18] * 3
    for v in me.vertices:
        co = mw @ v.co
        pts.append(co)
        for i in range(3):
            c = co[i]
            if c < mn[i]:
                mn[i] = c
            if c > mx[i]:
                mx[i] = c
    tris = sum(len(p.loop_indices) - 2 for p in me.polygons)
    seen = {}
    for co in pts:
        seen.setdefault((round(co.x, 5), round(co.y, 5), round(co.z, 5)), co)
    uniq = list(seen.values())
    return uniq, raw, tris, [mx[i] - mn[i] for i in range(3)]


def tree_of(pts):
    return build_kdtree(pts)


def hit_count(pts, kt, rot, maxdist):
    """把 pts 逐点经 rot 变换后在 kt 里数命中（≤maxdist）。"""
    hit = 0
    for co in pts:
        _c, _i, d = kt.find(rot @ co)
        if d <= maxdist:
            hit += 1
    return hit


new_pts, new_raw, new_tris, new_bbox = collect_points("obj", OBJ)
old_pts, old_raw, old_tris, old_bbox = collect_points("glb", GLB)

cands = {
    "0": Matrix.Identity(3).to_4x4(),
    "Z90": Matrix.Rotation(1.5707963, 4, "Z"),
    "Z180": Matrix.Rotation(3.1415926, 4, "Z"),
    "Z-90": Matrix.Rotation(-1.5707963, 4, "Z"),
}

kt_old = tree_of(old_pts)
kt_new = tree_of(new_pts)

axis = {}
best, best_score = None, -1.0
for tag, rot in cands.items():
    fwd = hit_count(new_pts, kt_old, rot, MAXDIST)
    inv = hit_count(old_pts, kt_new, rot.inverted(), MAXDIST)
    score = (fwd / max(len(new_pts), 1) + inv / max(len(old_pts), 1)) / 2
    axis[tag] = {"fwd": fwd, "rev": inv, "score": round(score, 4)}
    if score > best_score:
        best, best_score = tag, score

tri_ratio = min(new_tris, old_tris) / max(new_tris, old_tris, 1) if max(new_tris, old_tris) else 0
bbox_swap = sorted([round(x, 3) for x in new_bbox]) == sorted([round(x, 3) for x in old_bbox])

if tri_ratio >= 0.99 and best_score >= 0.95:
    verdict = "same"
elif best_score >= 0.90 and tri_ratio >= 0.8:
    verdict = "near"      # 同族但有小差异（补焊/删件级）——要人工看 delta 再定
elif best_score >= 0.40:
    verdict = "partial"   # 只对上躯干 = 不同批次网格，重绑
else:
    verdict = "diff"

result = {
    "tag": TAG,
    "obj": {"path": OBJ, "uniq_verts": len(new_pts), "raw_verts": new_raw,
            "tris": new_tris, "bbox": [round(x, 4) for x in new_bbox]},
    "glb": {"path": GLB, "uniq_verts": len(old_pts), "raw_verts": old_raw,
            "tris": old_tris, "bbox": [round(x, 4) for x in old_bbox]},
    "maxdist_mm": int(MAXDIST * 1000),
    "tri_ratio": round(tri_ratio, 4),
    "bbox_dims_sorted_equal": bbox_swap,
    "axis_hits": axis,
    "best": best,
    "best_score": round(best_score, 4),
    "verdict": verdict,
}

if OUT:
    write_json(OUT, result, indent=1)

print("SAMECHECK|" + json.dumps({k: result[k] for k in
      ("tag", "tri_ratio", "best", "best_score", "verdict")}, ensure_ascii=False)
      + "|obj=%d/%d glb=%d/%d" % (new_tris, len(new_pts), old_tris, len(old_pts)))
