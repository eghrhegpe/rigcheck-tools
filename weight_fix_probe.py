# -*- coding: utf-8 -*-
"""weight_fix_probe.py — 权重侧修复的可用性实验（归一化 / 拉普拉斯平滑），量在 glb 交付口径。

    blender -b chain_koharu_pin3.blend --python weight_fix_probe.py -- \
        --variant norm|smooth --alpha 0.3 --iters 2 \
        --poses "DEF-spine.002:70,-70" --out reports/weight_bind_2026-12-09/koharu_norm.json

只读 blend：变体只在本进程内改权重，导出 glb 后量形变；交付件不动。
判读口径与闸门一致：skin 类并集、边≥2mm、p99.9 比值 + ELS + 绝对毫米。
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
    o = {"variant": "norm", "alpha": 0.3, "iters": 2,
         "poses": "DEF-spine.002:70,-70", "out": "weight_fix.json", "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] == "--variant":
            o["variant"] = argv[i + 1]; i += 2
        elif argv[i] == "--alpha":
            o["alpha"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--iters":
            o["iters"] = int(argv[i + 1]); i += 2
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
    if not arms:
        return None
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a))


def skin_meshes(arm):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) == "skin"]


def read_weights(m):
    names = [g.name for g in m.vertex_groups]
    n = len(m.data.vertices)
    w = [dict() for _ in range(n)]
    for v in m.data.vertices:
        for g in v.groups:
            if g.weight > 1e-5:
                w[v.index][names[g.group]] = g.weight
    return w


def write_weights(m, w):
    for vg in m.vertex_groups:
        vg.remove(list(range(len(m.data.vertices))))
    names = [g.name for g in m.vertex_groups]
    idx = {n: i for i, n in enumerate(names)}
    for vi, d in enumerate(w):
        for bone, wt in d.items():
            if wt <= 1e-5 or bone not in idx:
                continue
            m.vertex_groups[idx[bone]].add([vi], float(wt), "REPLACE")


def normalize(w):
    out = []
    for d in w:
        s = sum(d.values())
        out.append({k: v / s for k, v in d.items()} if s > 1e-9 else {})
    return out


def smooth(m, w, alpha, iters, max_inf=4, floor=0.004):
    """拉普拉斯平滑权重；每轮后归一化并只保 top max_inf（glTF 主用 4 骨）。"""
    nb = [[] for _ in range(len(w))]
    for e in m.data.edges:
        a, b = e.vertices
        nb[a].append(b); nb[b].append(a)
    for _ in range(max(1, iters)):
        new = []
        for vi, d in enumerate(w):
            acc = {k: (1 - alpha) * v for k, v in d.items()}
            nbs = nb[vi]
            if nbs:
                f = alpha / len(nbs)
                for j in nbs:
                    for k, v in w[j].items():
                        acc[k] = acc.get(k, 0.0) + f * v
            acc = {k: v for k, v in acc.items() if v >= floor}
            acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:max_inf])
            s = sum(acc.values())
            new.append({k: v / s for k, v in acc.items()} if s > 0 else {})
        w = new
    return w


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


def measure(arm, meshes, poses, world=True):
    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    rows = []
    for bone, deg in poses:
        if isinstance(deg, mathutils.Matrix):
            ok = pose_by_world(arm, bone, deg)
            shown = 0.0
        else:
            ok = ps._pose2(arm, bone, deg, 0.0)
            shown = deg
        if not ok:
            rows.append({"bone": bone, "deg": deg, "missing": True})
            continue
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
                     "p999": round(float(r["p999"]), 3),
                     "els": round(float(r["els"]), 4),
                     "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
                     "abs_max_mm": round(float(r["abs_max_mm"]), 1),
                     "max_disp_mm": round(disp * 1000, 1),
                     "n": int(r["n"])})
        ps._clear(arm)
    return rows


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    arm = pick_arm()
    meshes = skin_meshes(arm)
    W0 = {m.name: read_weights(m) for m in meshes}

    # 变化幅度（仅记录）
    chg = []
    for m in meshes:
        w0 = W0[m.name]
        if o["variant"] == "norm":
            w1 = normalize([dict(d) for d in w0])
        else:
            w1 = smooth(m, [dict(d) for d in w0], o["alpha"], o["iters"])
        write_weights(m, w1)
        for a, b in zip(w0, w1):
            keys = set(a) | set(b)
            chg.append(sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys))
    print("WBFIX %s blend 侧权重 L1 变化 中位 %.3f 均值 %.3f 最大 %.3f"
          % (o["variant"], float(np.median(chg)), float(np.mean(chg)), float(np.max(chg))))

    # 先在 blend 侧记世界旋转，再导出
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
    for r in rows:
        r["deg"] = 0 if r.get("missing") else r["deg"]
    data = {"asset": o["asset"], "variant": o["variant"],
            "alpha": o["alpha"], "iters": o["iters"],
            "blend_chg": {"l1_med": round(float(np.median(chg)), 3),
                          "l1_mean": round(float(np.mean(chg)), 3),
                          "l1_max": round(float(np.max(chg)), 3)},
            "poses": rows}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for r in rows:
        if r.get("missing"):
            print("WBFIX %-17s 缺骨" % r["bone"]); continue
        print("WBFIX %-17s  p999 %.2f  ELS %.3f  abs %.1fmm  max %.1fmm  disp %.1fmm  n=%d"
              % (r["bone"], r["p999"], r["els"], r["abs_p999_mm"], r["abs_max_mm"],
                 r["max_disp_mm"], r["n"]))
    print("WBFIX -> %s" % out)


main()
