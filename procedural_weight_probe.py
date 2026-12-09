# -*- coding: utf-8 -*-
"""procedural_weight_probe.py — 算法权重对照：按「顶点到骨段距离」重算权重，量 glb 形变。

    blender -b chain_koharu_pin3.blend --python procedural_weight_probe.py -- \
        --sigma 40 --top 3 --poses "DEF-spine.002:70" --out reports/.../koharu_proc40.json

用途（ADR §二十.49）：判断 3.03 的应变是「作者权重差」还是「LBS 在 70° 的物理上限」。
若算法权重能把应变压到 1.x，说明体重可救；若同样 3.x，说明是线性蒙皮+角度的极限。
只读：本进程内替换权重，导出 glb 后量。
"""
import json
import sys
from pathlib import Path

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
    o = {"sigma": 40.0, "top": 3, "poses": "DEF-spine.002:70", "out": "proc.json",
         "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] == "--sigma":
            o["sigma"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--top":
            o["top"] = int(argv[i + 1]); i += 2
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


def bone_segments(arm):
    """可形变骨：DEF-* 且有顶点组在用；返回 [(名, 头, 尾)]（世界空间 rest）。"""
    segs = []
    for pb in arm.pose.bones:
        if not pb.bone.use_deform:
            continue
        m = arm.matrix_world @ pb.bone.matrix_local
        head = np.array(m.translation)
        tail = np.array(m @ mathutils.Vector((0.0, pb.bone.length, 0.0)))
        segs.append((pb.name, head, tail))
    return segs


def dist_to_seg(P, a, b):
    """(n,3) 点到线段距离。"""
    ab = b - a
    denom = float(ab @ ab) or 1e-9
    t = np.clip(((P - a) @ ab) / denom, 0.0, 1.0)
    q = a + t[:, None] * ab[None, :]
    return np.linalg.norm(P - q, axis=1)


def apply_procedural(m, segs, sigma_mm, top):
    co = ps._co(m)
    names = [s[0] for s in segs]
    sigma = sigma_mm / 1000.0
    D = np.stack([dist_to_seg(co, a, b) for _, a, b in segs], axis=1)  # (n, B)
    Wt = np.exp(-(D / sigma) ** 2)
    keep = np.argsort(-Wt, axis=1)[:, :top]
    idx = np.array([g.name for g in m.vertex_groups])
    for vg in m.vertex_groups:
        vg.remove(list(range(len(m.data.vertices))))
    rows = {n: [] for n in names}
    for vi in range(len(co)):
        ks = keep[vi]
        ws = Wt[vi, ks]
        s = ws.sum()
        if s < 1e-9:
            continue
        for k, w in zip(ks, ws):
            rows[names[k]].append((vi, float(w / s)))
    for n, lst in rows.items():
        if n not in idx or not lst:
            continue
        vg = m.vertex_groups[n]
        for vi, w in lst:
            vg.add([vi], w, "REPLACE")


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
        rows.append({"bone": bone, "deg": shown, "p999": round(float(r["p999"]), 3),
                     "els": round(float(r["els"]), 4),
                     "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
                     "abs_max_mm": round(float(r["abs_max_mm"]), 1),
                     "max_disp_mm": round(disp * 1000, 1), "n": int(r["n"])})
        ps._clear(arm)
    return rows


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    arm = pick_arm(); meshes = skin_meshes(arm)
    segs = bone_segments(arm)
    for m in meshes:
        apply_procedural(m, segs, o["sigma"], o["top"])
    print("PROC sigma %.0fmm top%d 骨段 %d 件 %d" % (o["sigma"], o["top"], len(segs), len(meshes)))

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

    data = {"asset": o["asset"], "sigma_mm": o["sigma"], "top": o["top"],
            "bones": len(segs), "poses": rows}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for r in rows:
        if r.get("missing"):
            print("PROC %-17s 缺骨" % r["bone"]); continue
        print("PROC %-17s%+4.0f  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  disp %.1f"
              % (r["bone"], r["deg"], r["p999"], r["els"], r["abs_p999_mm"],
                 r["abs_max_mm"], r["max_disp_mm"]))
    print("PROC -> %s" % out)


main()
