# -*- coding: utf-8 -*-
"""weight_sleeve_isolate.py — 袖口壳隔离试验：整壳只跟臂链，消除跨躯干撕扯

    blender -b asset.blend --python tools/weight/weight_sleeve_isolate.py -- --out o.blend [--json r.json] [--side L] [--ratio 0.6]

做法：
  1. 用 mesh_topo.component_labels 求连通壳；
  2. 壳内顶点 ≥ratio 的主导骨属于肩/臂/手链 → 判为「袖口壳」；
  3. 整壳重算权重：只在 shoulder/upper_arm/forearm/hand（同侧）里按到骨段距离反四次方取前 2，
     壳内再平滑 6 轮。壳外不动。
预期：袖口不再被躯干侧顶点拽开；代价是肩端过渡可能偏硬。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from proc_io import write_json  # noqa: E402

import bpy
from core.weight import group_name_map  # noqa: E402
from core.geom import seg_dist as _dist  # noqa: E402  （唯一实现：core/geom.py）
from core.mesh_scan import mesh_adjacency, mesh_edges  # noqa: E402
from core.weight_blend import neighbor_avg_blend  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402
from core.mesh_topo import component_labels

ARM_BASES = {"shoulder", "upper_arm", "forearm", "hand"}


def _args():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    o = spec(defaults={'out': '', 'json': '', 'side': 'L', 'ratio': 0.6}, options={'out': 'out', 'json': 'json', 'side': 'side', 'ratio': 'ratio'}, casts={'ratio': float})
    return o["out"], o["json"], o["side"], o["ratio"]


def main() -> int:
    out, json_out, side, ratio = _args()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-")))
    body = pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500
                             and not o.name.startswith("WGT-")])
    mw = arm.matrix_world
    bones = {b.name: (mw @ b.head_local, mw @ b.tail_local)
             for b in arm.data.bones
             if b.name.startswith("DEF-") and b.name[4:].split(".")[0] in ARM_BASES
             and b.name.endswith("." + side)}
    gi = group_name_map(body)
    labels = component_labels(len(body.data.vertices), mesh_edges(body.data))
    dom = []
    for v in body.data.vertices:
        best, bw = "", 0.0
        for g in v.groups:
            if g.weight > bw:
                best, bw = gi.get(g.group, ""), g.weight
        dom.append(best)

    shells = {}
    for i, l in enumerate(labels):
        shells.setdefault(l, []).append(i)

    chosen, reports = [], []
    for sid, vs in shells.items():
        arm_share = sum(1 for i in vs if dom[i][4:].split(".")[0] in ARM_BASES) / len(vs)
        rep = {"shell": sid, "verts": len(vs), "arm_share": round(arm_share, 2)}
        if arm_share >= ratio and len(vs) > 30:
            chosen.append((sid, vs))                 # 整壳隔离
            rep["selected"] = "shell"
        elif arm_share >= 0.4 and len(vs) > 1000:
            sub = [i for i in vs if dom[i][4:].split(".")[0] in ARM_BASES]
            chosen.append((sid, sub))                # 大壳内按顶点子集隔离
            rep["selected"] = "subset"
        reports.append(rep)

    co = [body.matrix_world @ v.co for v in body.data.vertices]
    touched = []
    for sid, vs in chosen:
        # 只保留臂骨 DEF 组里的权重
        for n in bones:
            g = body.vertex_groups.get(n)
            if g is None:
                body.vertex_groups.new(name=n)
        W = {}
        for i in vs:
            ds = sorted(((_dist(co[i], *bones[n]), n) for n in bones), key=lambda t: t[0])[:2]
            ws = [(1.0 / (d + 1e-5) ** 4, n) for d, n in ds]
            s = sum(w for w, _ in ws)
            W[i] = {n: w / s for w, n in ws}
        _adj_all = mesh_adjacency(body.data)
        _vset = set(vs)
        adj = {i: [j for j in _adj_all.get(i, ()) if j in _vset] for i in vs}
        W = neighbor_avg_blend(W, adj, iterations=6, self_weight=0.5)
        for i in vs:
            for g in body.vertex_groups:
                if g.name.startswith("DEF-"):
                    g.remove([i])
            for n2, w2 in sorted(W[i].items(), key=lambda t: -t[1])[:2]:
                body.vertex_groups[n2].add([i], w2, "REPLACE")
        touched.append(len(vs))

    rep = {"asset": Path(bpy.data.filepath).name, "side": side, "ratio": ratio,
           "shells": len(shells), "selected_shells": len(chosen),
           "touched_verts": sum(touched), "report": sorted(reports, key=lambda r: -r["arm_share"])[:12]}
    print("SLEEVE shells=%d selected=%d verts=%d" % (len(shells), len(chosen), sum(touched)))
    for r in rep["report"]:
        print("  shell %-4s v=%-5d arm_share=%.2f %s" % (r["shell"], r["verts"], r["arm_share"],
                                                         "SELECTED" if r.get("selected") else ""))
    if out:
        bpy.ops.wm.save_as_mainfile(filepath=out)
    if json_out:
        rep["report"] = [{k: (str(v) if k == "shell" else v) for k, v in r.items()} for r in rep["report"]]
        write_json(Path(json_out), rep, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
