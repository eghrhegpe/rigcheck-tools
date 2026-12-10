# -*- coding: utf-8 -*-
"""seam_audit.py — 切缝体检：分「哪两件」「权重差多少」「摆后开多大」三件事一起看。

    blender -b x.blend --python seam_audit.py -- [--total 70] [--influences 4|all] [--topn 12] [--out r.json]

为什么（ADR §二十.58）：§二十.54 只报了「256 对 >1mm」，没说这些缝在哪、权重差多少、
是谁没跟上。修权重要么按件对下手，要么按骨下手，得先知道分布。
口径：glb（导出→重导入，无约束骨链），整链均摊 total° 到 6 节脊柱，量贴合点分离。
"""
import json
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
import mathutils

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pose_sweep as ps  # noqa: E402

SPINE = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"total": 70.0, "influences": "4", "topn": 12, "out": "seam_audit.json",
         "grid": 1e-4, "bones": ""}
    i = 0
    while i < len(argv):
        if argv[i] in ("--out", "--influences"):
            o[argv[i][2:]] = argv[i + 1]; i += 2
        elif argv[i] == "--total":
            o["total"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--topn":
            o["topn"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--bones":
            o["bones"] = argv[i + 1]; i += 2
        elif argv[i] == "--grid":
            o["grid"] = float(argv[i + 1]); i += 2
        else:
            i += 1
    return o


def pick_arm():
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a))


def main():
    o = parse_argv()
    bpy.ops.export_scene.gltf(filepath="/tmp/seam_audit.glb", export_format="GLB",
                              export_skins=True,
                              export_all_influences=(o["influences"] == "all"),
                              export_materials="NONE", use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath="/tmp/seam_audit.glb")
    arm = pick_arm()
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
              and len(m.vertex_groups)]
    names = [m.name for m in meshes]
    rest = {m.name: ps._co(m) for m in meshes}

    # 权重（读的是 glb 里的 vertex group）
    W = []
    for m in meshes:
        g = {vg.index: vg.name for vg in m.vertex_groups}
        W.append([{g[x.group]: x.weight for x in v.groups if x.weight > 0}
                  for v in m.data.vertices])

    P = np.concatenate([rest[n] for n in names])
    owner = np.concatenate([np.full(len(rest[n]), k) for k, n in enumerate(names)])
    off = np.concatenate([[0], np.cumsum([len(rest[n]) for n in names])])
    key = np.round(P / o["grid"]).astype(np.int64)
    order = np.lexsort((key[:, 2], key[:, 1], key[:, 0]))
    ks, idx = key[order], order
    pr = np.where(np.all(ks[1:] == ks[:-1], axis=1))[0]
    a, b = idx[pr], idx[pr + 1]
    keep = owner[a] != owner[b]
    a, b = a[keep], b[keep]

    def wget(g):
        k = int(np.searchsorted(off, g, side="right") - 1)
        return W[k][g - off[k]]

    L1 = []
    for i, j in zip(a, b):
        wa, wb = wget(int(i)), wget(int(j))
        L1.append(sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0))
                      for k in set(wa) | set(wb)))
    L1 = np.array(L1)

    # 摆姿势
    ps._clear(arm)
    bones = ([b.strip() for b in o["bones"].split(",") if b.strip()]
             if o["bones"] else SPINE)
    R = mathutils.Matrix.Rotation(np.radians(o["total"] / len(bones)), 3, "X")
    for n in bones:
        pb = arm.pose.bones.get(n)
        if pb is None:
            continue
        m3 = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m3.inverted() @ R @ m3).to_quaternion()
    ps._flush()
    cur = np.concatenate([ps._co(m) for m in meshes])
    gap = np.linalg.norm(cur[a] - cur[b], axis=1) * 1000.0

    pairs = Counter("%s|%s" % (names[int(owner[x])], names[int(owner[y])])
                    for x, y in zip(a, b))
    rows = []
    for p, cnt in pairs.most_common():
        k = [i for i, (x, y) in enumerate(zip(a, b))
             if "%s|%s" % (names[int(owner[x])], names[int(owner[y])]) == p]
        g = gap[k]; l = L1[k]
        rows.append({"pair": p, "n": cnt,
                     "gap_p99": round(float(np.quantile(g, .99)), 2),
                     "gap_max": round(float(g.max()), 2),
                     "gt1": int((g > 1).sum()),
                     "wL1_med": round(float(np.median(l)), 4),
                     "wL1_max": round(float(l.max()), 4)})

    # 单点 Top：谁在开、差在哪根骨
    ord_ = np.argsort(-gap)[:o["topn"]]
    top = []
    for i in ord_:
        wa, wb = wget(int(a[i])), wget(int(b[i]))
        diff = sorted(((abs(wa.get(nm, 0.0) - wb.get(nm, 0.0)), nm) for nm in set(wa) | set(wb)),
                      reverse=True)[:3]
        top.append({"pair": "%s|%s" % (names[int(owner[a[i]])], names[int(owner[b[i]])]),
                    "gap_mm": round(float(gap[i]), 2),
                    "rest": [round(float(v), 3) for v in P[a[i]]],
                    "wL1": round(float(L1[i]), 4),
                    "top_bones": [[nm, round(d, 3)] for d, nm in diff if d > 1e-6]})

    print("SEAM %d 对｜>1mm %d｜gap p50/p99/max %.1f/%.1f/%.1fmm"
          % (len(a), int((gap > 1).sum()),
             float(np.median(gap)), float(np.quantile(gap, .99)), float(gap.max())))
    for r in rows[:10]:
        print("SEAM %-26s n=%-4d gap p99 %6.1f max %6.1f  >1mm %-3d  wL1 med %.3f max %.3f"
              % (r["pair"], r["n"], r["gap_p99"], r["gap_max"], r["gt1"],
                 r["wL1_med"], r["wL1_max"]))
    for t in top[:6]:
        print("SEAM TOP %-26s gap %5.1fmm wL1 %.2f 骨 %s"
              % (t["pair"], t["gap_mm"], t["wL1"], t["top_bones"]))

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"total": o["total"], "influences": o["influences"],
                   "summary": {"pairs": len(a), "gt1": int((gap > 1).sum()),
                               "gap_p99": round(float(np.quantile(gap, .99)), 2),
                               "gap_max": round(float(gap.max()), 2)},
                   "pairs": rows, "top": top}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
