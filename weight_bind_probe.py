# -*- coding: utf-8 -*-
"""weight_bind_probe.py — 权重绑定诊断：把形变尾部按「跨骨对」拆开，并查权重本身是否干净。

    blender -b chain_koharu_pin3.blend --python weight_bind_probe.py -- \
        --out reports/weight_bind_2026-12-09/koharu.json --poses "DEF-spine.002:70,-70"

只读探针：在 blend 上取姿势的世界旋转 → 导出 glb（无约束）→ 重导入同姿势量形变，
不改 blend。回答三件事：
  1. 交付（glb）权重是否干净：每顶点影响数分布、权重和是否=1、top1 是否过软；
  2. 尾部是哪几个**跨骨对**顶出来的（p99.9 比值 / 绝对毫米），不是哪颗「坏顶点」；
  3. 跨骨边上两端权重差（top4 L1）与伸高的关系——区分「权重台阶」与「几何切缝」。
"""
import json
import sys
from collections import defaultdict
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

MIN_MM = 2.0


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "weight_bind.json", "poses": "DEF-spine.002:70,-70", "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--poses":
            o["poses"] = argv[i + 1]; i += 2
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


def meshes_of(arm, cls="skin"):
    ms = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm]
    return [m for m in ms if ps.klass(m.name) == cls]


def world_rot(arm, bone):
    pb = arm.pose.bones[bone]
    m_rest = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    m_pose = (arm.matrix_world @ pb.matrix).to_3x3()
    return m_pose @ m_rest.inverted()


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


def weights_of(meshes):
    """每件：[(骨名, 权重)] 降序 + 主导骨名数组 + top1 权重 + 影响数 + 权重和。"""
    out = {}
    for m in meshes:
        names = [g.name for g in m.vertex_groups]
        dom, top1, ninf, wsum, top4 = [], [], [], [], []
        for v in m.data.vertices:
            ws = sorted(((names[g.group], g.weight) for g in v.groups if g.weight > 1e-5),
                        key=lambda t: -t[1])
            s = sum(w for _, w in ws)
            wsum.append(s)
            ninf.append(len(ws))
            top1.append(ws[0][1] if ws else 0.0)
            dom.append(ws[0][0] if ws else "?")
            top4.append([(n, w) for n, w in ws[:4]])
        out[m.name] = {"dom": dom, "top1": np.array(top1), "ninf": np.array(ninf),
                       "wsum": np.array(wsum), "top4": top4}
    return out


def l1_pair(a, b):
    wa = dict(a); wb = dict(b)
    keys = set(wa) | set(wb)
    return sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in keys)


def probe(arm, meshes, poses, world):
    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}
    rows = []
    for bone, deg in poses:
        ok = pose_by_world(arm, bone, deg) if world else ps._pose2(arm, bone, deg, 0.0)
        if not ok:
            rows.append({"bone": bone, "deg": deg, "missing": True})
            continue
        cur = {m.name: ps._co(m) for m in meshes}
        pairs = defaultdict(lambda: {"n": 0, "ratio": [], "absmm": [], "l1": [], "stretch": []})
        gal, gr, ga, gw = [], [], [], []
        for n, e in edges.items():
            if not len(e):
                continue
            k = base[n] >= MIN_MM / 1000.0
            if not k.any():
                continue
            e = e[k]
            l0 = base[n][k]
            l1 = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
            ratio = l1 / l0
            absmm = (l1 - l0) * 1000.0
            dom = W[n]["dom"]
            da = np.array([dom[i] for i in e[:, 0]])
            db = np.array([dom[i] for i in e[:, 1]])
            for i in range(len(e)):
                a, b = da[i], db[i]
                key = a if a == b else (a + "|" + b if a < b else b + "|" + a)
                g = pairs[key]
                g["n"] += 1
                g["ratio"].append(ratio[i])
                g["absmm"].append(absmm[i])
                lv = l1_pair(W[n]["top4"][e[i, 0]], W[n]["top4"][e[i, 1]])
                g["l1"].append(lv)
                gal.append(lv); gr.append(ratio[i]); ga.append(absmm[i])
                gw.append((float(absmm[i]), float(ratio[i]), float(lv), float(l0[i]), a, b, n))
        if not pairs:
            print("WBPROBE DBG pairs空：edges件=%d" % len(edges))
        out = []
        for key, g in pairs.items():
            if g["n"] < 200:
                continue
            r = np.array(g["ratio"]); a = np.array(g["absmm"]); l = np.array(g["l1"])
            out.append({"pair": key, "n": g["n"],
                        "p999": round(float(np.percentile(r, 99.9)), 3),
                        "abs_p999_mm": round(float(np.percentile(a, 99.9)), 1),
                        "abs_max_mm": round(float(a.max()), 1),
                        "l1_med": round(float(np.median(l)), 3),
                        "stretch_share": round(float((r > 2.0).mean()), 4)})
        out.sort(key=lambda x: -x["abs_p999_mm"])
        la, rr, aa = np.array(gal), np.array(gr), np.array(ga)
        bins = [(0, 0.02), (0.02, 0.05), (0.05, 0.1), (0.1, 9)]
        binrows = []
        for lo, hi in bins:
            k = (la >= lo) & (la < hi)
            if not k.any():
                continue
            binrows.append({"l1": "%g-%g" % (lo, hi), "n": int(k.sum()),
                            "p999": round(float(np.percentile(rr[k], 99.9)), 3),
                            "abs_p999_mm": round(float(np.percentile(aa[k], 99.9)), 1),
                            "abs_max_mm": round(float(aa[k].max()), 1),
                            "stretch_share": round(float((rr[k] > 2.0).mean()), 4)})
        worst = sorted(gw, key=lambda t: -t[0])[:5]
        shown = 0.0 if isinstance(deg, mathutils.Matrix) else deg
        rows.append({"bone": bone, "deg": shown, "pairs": out[:14], "l1_bins": binrows,
                     "worst_edges": [{"abs_mm": w[0], "ratio": w[1], "l1": w[2],
                                      "l0_mm": round(w[3] * 1000, 2), "a": w[4], "b": w[5],
                                      "part": w[6]} for w in worst]})
        ps._clear(arm)
    return rows


def main():
    o = parse_argv()
    poses = poses_of(o["poses"])
    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)

    arm = pick_arm()
    meshes = meshes_of(arm)
    if not meshes:
        print("WBPROBE 没有可用的 skin 件"); return
    global W
    W = weights_of(meshes)
    # 权重体检（blend 侧，交付侧还应看 glb 是否截断）
    ninf = np.concatenate([W[m.name]["ninf"] for m in meshes])
    wsum = np.concatenate([W[m.name]["wsum"] for m in meshes])
    top1 = np.concatenate([W[m.name]["top1"] for m in meshes])
    hist = {str(i): int((ninf == i).sum()) for i in sorted(set(ninf.tolist()))}
    hygiene = {
        "verts": int(len(ninf)),
        "influence_hist": hist,
        "max_influences": int(ninf.max()),
        "wsum_median": round(float(np.median(wsum)), 4),
        "wsum_min": round(float(wsum.min()), 4),
        "wsum_max": round(float(wsum.max()), 4),
        "wsum_bad": int((np.abs(wsum - 1.0) > 1e-3).sum()),
        "top1_median": round(float(np.median(top1)), 3),
        "top1_lt_0.5": round(float((top1 < 0.5).mean()), 4),
        "top1_lt_0.3": round(float((top1 < 0.3).mean()), 4),
    }
    print("WBPROBE 权重体检 v%d 影响数分布 %s 最大 %d ｜ 权重和 中位 %.4f 范围 %.4f–%.4f 偏差>1e-3 %d ｜ top1 中位 %.3f，<0.5 占 %.1f%%，<0.3 占 %.1f%%"
          % (hygiene["verts"], hist, hygiene["max_influences"], hygiene["wsum_median"],
             hygiene["wsum_min"], hygiene["wsum_max"], hygiene["wsum_bad"],
             hygiene["top1_median"], 100 * hygiene["top1_lt_0.5"],
             100 * hygiene["top1_lt_0.3"]))

    world_R = []
    for bone, deg in poses:
        ok = ps._pose2(arm, bone, deg, 0.0)
        world_R.append(world_rot(arm, bone) if ok else None)
    ps._clear(arm)

    glb = out.with_suffix(".glb")
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_skins=True,
                              export_all_influences=True, export_materials="NONE",
                              use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    arm2 = pick_arm(); meshes2 = meshes_of(arm2)
    W = weights_of(meshes2)
    glb_poses = [(b, (world_R[i] if world_R[i] is not None else d))
                 for i, (b, d) in enumerate(poses)]
    rows = probe(arm2, meshes2, glb_poses, world=True)

    ninf = np.concatenate([W[m.name]["ninf"] for m in meshes2])
    wsum = np.concatenate([W[m.name]["wsum"] for m in meshes2])
    g_hist = {str(i): int((ninf == i).sum()) for i in sorted(set(ninf.tolist()))}
    g_hyg = {"verts": int(len(ninf)), "influence_hist": g_hist,
             "max_influences": int(ninf.max()),
             "wsum_median": round(float(np.median(wsum)), 4),
             "wsum_bad": int((np.abs(wsum - 1.0) > 1e-3).sum())}
    print("WBPROBE glb 侧 v%d 影响数分布 %s 最大 %d ｜ 权重和 中位 %.4f 偏差>1e-3 %d"
          % (g_hyg["verts"], g_hist, g_hyg["max_influences"], g_hyg["wsum_median"],
             g_hyg["wsum_bad"]))

    data = {"asset": o["asset"], "blend_hygiene": hygiene, "glb_hygiene": g_hyg,
            "min_edge_mm": MIN_MM, "poses": rows}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for r in rows:
        if r.get("missing"):
            continue
        print("WBPROBE %s%+.0f 跨骨对（按 abs p99.9 排）" % (r["bone"], r["deg"]))
        for p in r["pairs"][:8]:
            print("    %-42s n=%-7d p999 %.2f  abs %.1fmm  max %.1fmm  L1中位 %.3f  >2x占 %.1f%%"
                  % (p["pair"], p["n"], p["p999"], p["abs_p999_mm"], p["abs_max_mm"],
                     p["l1_med"], 100 * p["stretch_share"]))
        print("  L1 分桶：")
        for b in r.get("l1_bins", []):
            print("    L1 %-9s n=%-7d p999 %.2f  abs %.1fmm  max %.1fmm  >2x占 %.1f%%"
                  % (b["l1"], b["n"], b["p999"], b["abs_p999_mm"], b["abs_max_mm"],
                     100 * b["stretch_share"]))
        print("  最坏 5 条边：")
        for w in r.get("worst_edges", []):
            print("    abs %.1fmm  %.2fx  L1 %.3f  L0 %.2fmm  %s vs %s  [%s]"
                  % (w["abs_mm"], w["ratio"], w["l1"], w["l0_mm"], w["a"], w["b"], w["part"]))
    print("WBPROBE -> %s" % out)


main()
