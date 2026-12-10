# -*- coding: utf-8 -*-
"""ruler_compare.py — 多参数对比：同一份 blend 在「不同量尺 × 不同 min_edge × bbone 开关 × 姿势」下读数。

    blender -b chain_koharu_pin3.blend --python ruler_compare.py -- \
        --out reports/ruler_2026-12-09/koharu.json --asset koharu \
        [--poses "DEF-spine.002:70,-70;DEF-upper_arm.R:-60,60"] [--bbone-off]

只读：不保存 blend、不改文件。存在的理由（ADR §二十.45）：
判词 2.58 被质疑「是不是尺子错」，这里把尺子的三个旋钮一次全拧一遍，
用跨档极差回答「这把尺对参数敏不敏感、对 bbone 有没有判别力」。
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import measure_metrics as mm  # noqa: E402
import pose_sweep as ps  # noqa: E402

MIN_EDGES_MM = (0.0, 0.5, 1.0, 2.0, 3.0, 4.0)


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "ruler_compare.json", "asset": "asset",
         "poses": "DEF-spine.002:70,-70;DEF-upper_arm.R:-60,60", "bbone_off": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif a == "--asset":
            o["asset"] = argv[i + 1]; i += 2
        elif a == "--poses":
            o["poses"] = argv[i + 1]; i += 2
        elif a == "--bbone-off":
            o["bbone_off"] = True; i += 1
        else:
            i += 1
    return o


def main():
    o = parse_argv()
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    arm = max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                     if m.type == "MESH" and m.parent == a))
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm]

    seg = sorted({b.bbone_segments for b in arm.data.bones})
    multi = sum(1 for b in arm.data.bones if b.bbone_segments > 1)
    if o["bbone_off"]:
        for b in arm.data.bones:
            b.bbone_segments = 1
        seg = [1]; multi = 0

    ps.BASE.clear()
    ps._clear(arm)
    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}

    poses = []
    for chunk in o["poses"].split(";"):
        if ":" not in chunk:
            continue
        bone, degs = chunk.split(":", 1)
        for d in [x for x in degs.split(",") if x.strip()]:
            poses.append((bone.strip(), float(d)))

    rows = []
    for bone, deg in poses:
        if not ps._pose2(arm, bone, deg, 0.0):
            continue
        cur = {m.name: ps._co(m) for m in meshes}
        l0_all, l1_all = [], []
        for n, e in edges.items():
            if not len(e):
                continue
            l0 = base[n]
            l1 = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
            l0_all.append(l0); l1_all.append(l1)
        l0 = np.concatenate(l0_all); l1 = np.concatenate(l1_all)
        per = {}
        for me_mm in MIN_EDGES_MM:
            r = mm.report(l0, l1, min_edge=me_mm / 1000.0)
            per["%.1f" % me_mm] = {k: (round(v, 4) if isinstance(v, float) else v)
                                   for k, v in r.items()}
        rows.append({"bone": bone, "deg": deg, "min_edge_mm": per})
    ps._clear(arm)

    # 跨档敏感度：p999 / els / abs_p999 在 min_edge 上的极差
    sens = {}
    for key in ("p999", "els", "abs_p999_mm", "abs_max_mm"):
        vals = [row["min_edge_mm"][k][key] for row in rows for k in row["min_edge_mm"]]
        sens[key] = {"min": round(min(vals), 3), "max": round(max(vals), 3),
                     "spread": round(max(vals) - min(vals), 3)}

    out = {"asset": o["asset"], "rig": arm.name, "parts": sorted(rest),
           "verts": int(sum(len(v) for v in rest.values())),
           "bbone_segments": seg, "bbone_multi": multi,
           "poses": rows, "sensitivity": sens,
           "min_edges_mm": list(MIN_EDGES_MM)}
    p = Path(o["out"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("RULER %s rig=%s bbone_multi=%d poses=%d -> %s"
          % (o["asset"], arm.name, multi, len(rows), p))
    for row in rows:
        line = " ".join("%s:%.2f" % (k, row["min_edge_mm"][k]["p999"]) for k in row["min_edge_mm"])
        print("RULER %s%+.0f p999[%s] %s" % (row["bone"], row["deg"], ",".join(row["min_edge_mm"]), line))


if __name__ == "__main__":
    main()
