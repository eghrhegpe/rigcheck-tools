# -*- coding: utf-8 -*-
"""mesh_long_edge_cut.py — 拓扑侧实验：把 >阈值 的长边切 N 刀，量 glb 口径形变与面数代价。

    blender -b chain_koharu_pin3.blend --python mesh/mesh_long_edge_cut.py -- \
        --thresh 40 --cuts 1 --poses "DEF-spine.002:70,-70" \
        --out reports/weight_bind_2026-12-09/koharu_cut40_1.json

只读 blend：切割只在本进程内改网格，导出 glb 后量；交付件不动。
判读：skin 类并集、边 ≥2mm、p99.9 + ELS + 绝对毫米，并与面数/DRAW 代价并列。
"""
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
import mathutils

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from proc_io import write_json  # noqa: E402
from riglib import pose_by_world, measure_poses, pick_arm_by_meshes, poses_of  # noqa: E402  （唯一实现在 riglib.py）
from core.xform import world_rot  # noqa: E402
from pose.pose_roundtrip import skin_meshes, pose_roundtrip_glb  # noqa: E402

import measure_metrics as mm  # noqa: E402
from pose import pose_sweep as ps    # noqa: E402
from core import pose_util    # noqa: E402


def parse_argv():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    return spec(defaults={'thresh': 40.0, 'cuts': 1, 'poses': 'DEF-spine.002:70,-70', 'out': 'cut.json', 'asset': 'asset'}, options={'thresh': 'thresh', 'cuts': 'cuts', 'poses': 'poses', 'out': 'out', 'asset': 'asset'}, casts={'thresh': float, 'cuts': int})




def cut_long(meshes, thresh_mm, cuts):
    n_cut = n_new = 0
    for m in meshes:
        bm = bmesh.new(); bm.from_mesh(m.data)
        bm.edges.ensure_lookup_table()
        sel = [e for e in bm.edges if e.calc_length() * 1000.0 > thresh_mm]
        if not sel:
            bm.free(); continue
        n_cut += len(sel)
        before = len(bm.verts)
        bmesh.ops.subdivide_edges(bm, edges=sel, cuts=cuts, use_grid_fill=False, smooth=0)
        n_new += len(bm.verts) - before
        bm.to_mesh(m.data); bm.free()
        m.data.update()
    return n_cut, n_new


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    arm = pick_arm_by_meshes(); meshes = skin_meshes(arm)
    v0 = sum(len(m.data.vertices) for m in meshes)
    f0 = sum(len(m.data.polygons) for m in meshes)
    e0 = sum(len(m.data.edges) for m in meshes)
    n_cut, n_new = cut_long(meshes, o["thresh"], o["cuts"])
    v1 = sum(len(m.data.vertices) for m in meshes)
    f1 = sum(len(m.data.polygons) for m in meshes)
    e1 = sum(len(m.data.edges) for m in meshes)
    print("CUT thresh %.0fmm cuts %d：切 %d 条，顶点 %d→%d（+%d），面 %d→%d，边 %d→%d"
          % (o["thresh"], o["cuts"], n_cut, v0, v1, n_new, f0, f1, e0, e1))

    out = Path(o["out"])
    arm2, meshes2, gposes = pose_roundtrip_glb(arm, poses, out)
    rows = measure_poses(arm2, meshes2, gposes)

    data = {"asset": o["asset"], "thresh_mm": o["thresh"], "cuts": o["cuts"],
            "cut_edges": n_cut,
            "verts": {"before": v0, "after": v1}, "faces": {"before": f0, "after": f1},
            "edges": {"before": e0, "after": e1}, "poses": rows}
    write_json(out, data, indent=1)
    for r in rows:
        if r.get("missing"):
            print("CUT %-17s 缺骨" % r["bone"]); continue
        print("CUT %-17s  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  n=%d"
              % (r["bone"], r["p999"], r["els"], r["abs_p999_mm"], r["abs_max_mm"], r["n"]))
    print("CUT -> %s" % out)


if __name__ == "__main__":
    main()
