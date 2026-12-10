# -*- coding: utf-8 -*-
"""long_edge_cut.py — 拓扑侧实验：把 >阈值 的长边切 N 刀，量 glb 口径形变与面数代价。

    blender -b chain_koharu_pin3.blend --python long_edge_cut.py -- \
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

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import measure_metrics as mm  # noqa: E402
import pose_sweep as ps  # noqa: E402
import pose_util  # noqa: E402


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"thresh": 40.0, "cuts": 1, "poses": "DEF-spine.002:70,-70",
         "out": "cut.json", "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] == "--thresh":
            o["thresh"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--cuts":
            o["cuts"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--poses":
            o["poses"] = argv[i + 1]; i += 2
        elif argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--asset":
            o["asset"] = argv[i + 1]; i += 2
        else:
            i += 1
    return o


def poses_of(spec):
    out = []
    for chunk in spec.split(";"):
        if ":" not in chunk:
            continue
        bone, degs = chunk.split(":", 1)
        for d in [x for x in degs.split(",") if x.strip()]:
            out.append((bone.strip(), float(d)))
    return out


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def skin_meshes(arm):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) == "skin"]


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


def world_rot(arm, bone):
    pb = arm.pose.bones[bone]
    mr = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    mp = (arm.matrix_world @ pb.matrix).to_3x3()
    return mp @ mr.inverted()


def pose_by_world(arm, bone, rot):
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    ps._clear(arm)
    pose_util.mute(pb)
    m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (m.inverted() @ rot @ m).to_quaternion()
    ps._flush()
    return True


def measure(arm, meshes, poses):
    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    rows = []
    for bone, deg in poses:
        if isinstance(deg, mathutils.Matrix):
            ok = pose_by_world(arm, bone, deg); shown = 0.0
        else:
            ok = ps._pose2(arm, bone, deg, 0.0); shown = deg
        if not ok:
            rows.append({"bone": bone, "deg": deg, "missing": True}); continue
        cur = {m.name: ps._co(m) for m in meshes}
        l0s, l1s, disp = [], [], 0.0
        for n, e in edges.items():
            if not len(e):
                continue
            k = base[n] >= mm.MIN_EDGE
            if not k.any():
                continue
            l0s.append(base[n][k])
            l1s.append(np.linalg.norm(cur[n][e[k][:, 0]] - cur[n][e[k][:, 1]], axis=1))
            disp = max(disp, float(np.linalg.norm(cur[n] - rest[n], axis=1).max()))
        l0 = np.concatenate(l0s); l1 = np.concatenate(l1s)
        r = mm.report(l0, l1, min_edge=mm.MIN_EDGE)
        rows.append({"bone": bone, "deg": shown,
                     "p999": round(float(r["p999"]), 3), "els": round(float(r["els"]), 4),
                     "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
                     "abs_max_mm": round(float(r["abs_max_mm"]), 1),
                     "max_disp_mm": round(disp * 1000, 1), "n": int(r["n"])})
        ps._clear(arm)
    return rows


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    arm = pick_arm(); meshes = skin_meshes(arm)
    v0 = sum(len(m.data.vertices) for m in meshes)
    f0 = sum(len(m.data.polygons) for m in meshes)
    e0 = sum(len(m.data.edges) for m in meshes)
    n_cut, n_new = cut_long(meshes, o["thresh"], o["cuts"])
    v1 = sum(len(m.data.vertices) for m in meshes)
    f1 = sum(len(m.data.polygons) for m in meshes)
    e1 = sum(len(m.data.edges) for m in meshes)
    print("CUT thresh %.0fmm cuts %d：切 %d 条，顶点 %d→%d（+%d），面 %d→%d，边 %d→%d"
          % (o["thresh"], o["cuts"], n_cut, v0, v1, n_new, f0, f1, e0, e1))

    world_R = []
    for bone, deg in poses:
        ok = ps._pose2(arm, bone, deg, 0.0)
        world_R.append(world_rot(arm, bone) if ok else None)
    ps._clear(arm)

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    glb = out.with_suffix(".glb")
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_skins=True,
                              export_all_influences=True, export_materials="NONE",
                              use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    arm2 = pick_arm(); meshes2 = skin_meshes(arm2)
    gposes = [(b, (world_R[i] if world_R[i] is not None else d))
              for i, (b, d) in enumerate(poses)]
    rows = measure(arm2, meshes2, gposes)

    data = {"asset": o["asset"], "thresh_mm": o["thresh"], "cuts": o["cuts"],
            "cut_edges": n_cut,
            "verts": {"before": v0, "after": v1}, "faces": {"before": f0, "after": f1},
            "edges": {"before": e0, "after": e1}, "poses": rows}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for r in rows:
        if r.get("missing"):
            print("CUT %-17s 缺骨" % r["bone"]); continue
        print("CUT %-17s  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  n=%d"
              % (r["bone"], r["p999"], r["els"], r["abs_p999_mm"], r["abs_max_mm"], r["n"]))
    print("CUT -> %s" % out)


main()
