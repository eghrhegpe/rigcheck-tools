"""bend_probe.py — 形变的第二读数：折角突变与三角塌陷（需 Blender 无头运行）

    blender -b --python _rigcheck/bend_probe.py -- --glb x.glb --out r.json [--quick] [--deg 45]

为什么要有它：现有形变闸门只量「边长绝对增量(mm)」（AGENTS「主指标是边长绝对增量」）。
文献把蒙皮布质量拆成三项——DeePSD(arXiv 2009.02715) 的 Edge Length / **Bend Angle**（邻面法线
余弦距离）/ Collision，ASMR(arXiv 2503.13579) 再加 ELS/ADE/MDE。**只有边长一项的是我们**。
绝对 mm 的代价实测在 `docs/718`：短三角被压扁 84% 时最大边长变化只有 3.79mm，闸门照样判通过。

本脚本只出**读数**，不进闸门、不写 asset.json、不设阈值（阈值走 b/χ 那套「读数先行」流程）。
口径：
  内边 = 恰被 2 个 loop_triangle 共享的边；折角 = 两侧面法线夹角（度），读数取 |posed − rest|；
  塌陷 = 三角面积 posed/rest（3D 真面积，折叠不改它，只有边长真变才改它）。
拓扑与坐标一律走 riglib（sample_world / fetch_tris 同一 evaluated 顶点序），别在这里再挑一次网格。
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Euler

# 工具仓目录：从本文件位置算，**不写死机器路径**
# （R38-F10 同族：仓根/工具目录写死成字面量 ⇒ 换机后脚本直接崩；
#  本仓其它 Blender 脚本统一用 `os.path.dirname(os.path.abspath(__file__))`）
RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RIG)
from riglib import (clear_pose, depsgraph_bbox, fetch_tris, import_model, mesh_children,  # noqa: E402
                    pick_armature, sample_world)
from rigcheck_util import argv_after_ddash, gate_mm  # noqa: E402

CORE = ("upperarm", "forearm", "hand", "thigh", "shin", "foot",
        "spine", "chest", "neck", "head", "hips")


def tri_topology(tris):
    """三角索引 → 内边表 (va, vb, faceA, faceB)：恰被 2 个三角共享的边。向量化，别逐边扫。"""
    e3 = np.stack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])  # (3,F,2)
    flat = np.sort(e3.reshape(-1, 2), axis=1)
    base = int(tris.max()) + 1
    key = flat[:, 0].astype(np.int64) * base + flat[:, 1]
    order = np.argsort(key, kind="stable")
    ks = key[order]
    newg = np.ones(len(ks), dtype=bool)
    newg[1:] = ks[1:] != ks[:-1]
    gstart = np.flatnonzero(newg)
    glen = np.diff(np.append(gstart, len(ks)))
    sel = np.flatnonzero(glen == 2)
    ia = order[gstart[sel]]
    ib = order[gstart[sel] + 1]
    return np.stack([flat[ia, 0], flat[ia, 1], ia // 3, ib // 3], axis=1)


def face_normals(co, tris):
    v0, v1, v2 = co[tris[:, 0]], co[tris[:, 1]], co[tris[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    area = 0.5 * np.linalg.norm(n, axis=1)
    nn = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.where(nn < 1e-12, 1.0, nn), area


def measure(rest_co, rest_tris, posed_co, top):
    inter = top
    n0, a0 = face_normals(rest_co, rest_tris)
    n1, a1 = face_normals(posed_co, rest_tris)
    va, vb, fa, fb = inter[:, 0], inter[:, 1], inter[:, 2], inter[:, 3]
    rest_ang = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n0[fa], n0[fb]), -1, 1)))
    pose_ang = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n1[fa], n1[fb]), -1, 1)))
    dcr = np.abs(pose_ang - rest_ang)
    L0 = np.linalg.norm(rest_co[va] - rest_co[vb], axis=1)
    L1 = np.linalg.norm(posed_co[va] - posed_co[vb], axis=1)
    ratio = np.where(a0 > 1e-12, a1 / np.where(a0 < 1e-12, 1.0, a0), 1.0)
    return {
        "d_stretch_mm": (np.abs(L1 - L0) * 1000.0),
        "d_crease": dcr,
        "area_ratio": ratio,
    }


def main():
    a = argv_after_ddash()
    glb = a[a.index("--glb") + 1]
    out = a[a.index("--out") + 1]
    deg = int(a[a.index("--deg") + 1]) if "--deg" in a else 45
    quick = "--quick" in a

    import_model(glb)
    arm = pick_armature()
    meshes = mesh_children(arm)
    clear_pose(arm)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    rest = sample_world(meshes, dg, want_edges=False)
    tris_map = fetch_tris(meshes, dg)
    lo, hi = depsgraph_bbox(meshes, dg)
    spans = [round(float(h - l), 3) for h, l in zip(hi, lo)]
    height = spans[2] if spans[2] >= max(spans[:2]) else max(spans)
    gm = gate_mm(height)
    print(f"REST meshes={len(rest)} tris={[len(t) for t in tris_map.values()]} "
          f"bbox_spans={spans} height={height:.3f} gate_mm={gm:.2f}")

    tops, rest_co, rest_tris = {}, {}, {}
    for name, co in rest.items():
        t = tris_map[name]
        tops[name] = tri_topology(t)
        rest_co[name] = co
        rest_tris[name] = t

    bones = [b for b in arm.data.bones if b.use_deform]
    if quick:
        bones = [b for b in bones if any(k in b.name.lower() for k in CORE)] or bones
    print(f"BONES {len(bones)}")

    rows = []
    for b in bones:
        for axis, an in ((0, "X"), (1, "Y"), (2, "Z")):
            for sign in (1, -1):
                clear_pose(arm)
                pb = arm.pose.bones.get(b.name)
                e = [0.0, 0.0, 0.0]
                e[axis] = math.radians(deg * sign)
                pb.rotation_euler = Euler(e, "XYZ")
                pb.rotation_mode = "XYZ"
                bpy.context.view_layer.update()
                dg = bpy.context.evaluated_depsgraph_get()
                posed = sample_world(meshes, dg, want_edges=False)
                ds, dc, ar = [], [], []
                for name in rest_co:
                    m = measure(rest_co[name], rest_tris[name], posed[name], tops[name])
                    ds.append(m["d_stretch_mm"])
                    dc.append(m["d_crease"])
                    ar.append(m["area_ratio"])
                ds = np.concatenate(ds)
                dc = np.concatenate(dc)
                ar = np.concatenate(ar)
                rows.append({
                    "bone": b.name, "axis": an, "deg": deg * sign,
                    "max_mm": round(float(ds.max()), 2),
                    "over_gate": int((ds > gm).sum()),
                    "crease_max": round(float(dc.max()), 1),
                    "crease_p99": round(float(np.quantile(dc, 0.99)), 1),
                    "crease_gt15": int((dc > 15).sum()),
                    "crease_gt30": int((dc > 30).sum()),
                    "crease_gt60": int((dc > 60).sum()),
                    "area_lt50": int((ar < 0.5).sum()),
                    "area_lt25": int((ar < 0.25).sum()),
                    "area_min": round(float(ar.min()), 3),
                })
    n = len(rows)
    oe = np.array([r["over_gate"] for r in rows], dtype=float)
    c30 = np.array([r["crease_gt30"] for r in rows], dtype=float)
    a50 = np.array([r["area_lt50"] for r in rows], dtype=float)
    summary = {
        "poses": n, "height_m": round(height, 3), "gate_mm": round(gm, 2),
        "poses_edge_clean": int((oe == 0).sum()),
        "edge_clean_but_crease30": int(((oe == 0) & (c30 > 0)).sum()),
        "edge_clean_but_area50": int(((oe == 0) & (a50 > 0)).sum()),
        "pearson_overgate_vs_crease30": round(float(np.corrcoef(oe, c30)[0, 1]), 3) if n > 2 else None,
        "max_crease_gt30_any": int(c30.max()),
        "total_interior_edges": int(sum(len(tops[k]) for k in tops)),
    }
    json.dump({"summary": summary, "rows": rows}, open(out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    worst = sorted(rows, key=lambda r: -r["crease_gt30"])[:6]
    for r in worst:
        print("  ", r["bone"], r["axis"], r["deg"], "over_gate", r["over_gate"],
              "crease30", r["crease_gt30"], "max", r["crease_max"],
              "area<50%", r["area_lt50"], "min", r["area_min"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
