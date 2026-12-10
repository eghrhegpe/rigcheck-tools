# -*- coding: utf-8 -*-
"""long_edge_probe.py — 定位跨关节长边：谁在跨、跨多长、是不是重复壳。

    blender -b chain_koharu_pin3.blend --python long_edge_probe.py -- --out reports/weight_bind_2026-12-09/long_edge.json

只读：按件统计边长分布，列出 >25mm 的长边（两端主导骨、z 区间、是否跨件重合），
并查「同坐标重复顶点」跨件分布（白牙/双壳的几何证据）。改拓扑前先知道改的是哪几条。
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pose_sweep as ps  # noqa: E402

LONG_MM = 25.0


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "long_edge.json", "asset": "asset"}
    i = 0
    while i < len(argv):
        if argv[i] in ("--out", "--asset"):
            o[argv[i][2:]] = argv[i + 1]; i += 2
        else:
            i += 1
    return o


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def weights_top(m):
    names = [g.name for g in m.vertex_groups]
    out = []
    for v in m.data.vertices:
        gs = sorted(((names[g.group], g.weight) for g in v.groups if g.weight > 1e-5),
                    key=lambda t: -t[1])
        out.append((gs[0][0] if gs else "?", gs[1][0] if len(gs) > 1 else "-"))
    return out


def main():
    o = parse_argv()
    arm = pick_arm()
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
              and ps.klass(m.name) == "skin"]
    parts, rows, dup = {}, [], defaultdict(list)
    seen = defaultdict(list)
    for m in meshes:
        co = ps._co(m)
        edges = ps._edges([m])[m.name]
        L = np.linalg.norm(co[edges[:, 0]] - co[edges[:, 1]], axis=1)
        top = weights_top(m)
        parts[m.name] = {"verts": int(len(co)), "edges": int(len(edges)),
                         "p50_mm": round(float(np.percentile(L, 50) * 1000), 2),
                         "p99_mm": round(float(np.percentile(L, 99) * 1000), 1),
                         "max_mm": round(float(L.max() * 1000), 1),
                         "n_gt_25": int((L > 0.025).sum()), "n_gt_50": int((L > 0.05).sum())}
        long_edges = edges[L > 0.025]
        for e in long_edges:
            a, b = e
            z0, z1 = float(co[a][2]), float(co[b][2])
            rows.append({"part": m.name, "mm": round(float(np.linalg.norm(co[a] - co[b]) * 1000), 1),
                         "a": top[a][0], "b": top[b][0],
                         "a2": top[a][1], "b2": top[b][1],
                         "z": [round(min(z0, z1), 3), round(max(z0, z1), 3)],
                         "p0": [round(float(x), 3) for x in co[a]],
                         "p1": [round(float(x), 3) for x in co[b]]})
        # 同坐标重复顶点：按 1e-4 网格哈希，记录跨件
        keys = np.round(co * 1e4).astype(np.int64)
        for i, k in enumerate(map(tuple, keys)):
            seen[k].append((m.name, i))
    cross = [{"k": list(k), "parts": sorted({p for p, _ in v})} for k, v in seen.items()
             if len({p for p, _ in v}) > 1]
    for c in cross: c["k"] = [int(x) for x in c["k"]]

    rows.sort(key=lambda r: -r["mm"])
    data = {"asset": o["asset"], "long_mm": LONG_MM, "parts": parts,
            "long_edges_top": rows[:40], "long_count": len(rows),
            "cross_part_dupes": {"n": len(cross), "sample": cross[:10]}}
    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    for n, p in sorted(parts.items()):
        print("LONGE %-14s v%-6d e%-6d p50 %5.1fmm p99 %5.1fmm max %6.1fmm  >25mm %-5d >50mm %d"
              % (n, p["verts"], p["edges"], p["p50_mm"], p["p99_mm"], p["max_mm"],
                 p["n_gt_25"], p["n_gt_50"]))
    print("LONGE 长边总数 %d（>%.0fmm），前 12 条：" % (len(rows), LONG_MM))
    for r in rows[:12]:
        print("    %-9s %6.1fmm  %s/%s vs %s/%s  z %.2f–%.2f"
              % (r["part"], r["mm"], r["a"], r["a2"], r["b"], r["b2"], r["z"][0], r["z"][1]))
    print("LONGE 跨件同坐标顶点 %d 组（前 3：%s）" % (len(cross), cross[:3]))
    print("LONGE -> %s" % out)


if __name__ == "__main__":
    main()
