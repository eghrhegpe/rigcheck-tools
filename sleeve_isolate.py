# -*- coding: utf-8 -*-
"""sleeve_isolate.py — 袖口壳隔离试验：整壳只跟臂链，消除跨躯干撕扯

    blender -b asset.blend --python sleeve_isolate.py -- --out o.blend [--json r.json] [--side L] [--ratio 0.6]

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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy
from mesh_topo import component_labels

ARM_BASES = {"shoulder", "upper_arm", "forearm", "hand"}


def _args():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out, json_out, side, ratio = "", "", "L", 0.6
    for i, a in enumerate(raw):
        if a == "--out":
            out = raw[i + 1]
        elif a == "--json":
            json_out = raw[i + 1]
        elif a == "--side":
            side = raw[i + 1]
        elif a == "--ratio":
            ratio = float(raw[i + 1])
    return out, json_out, side, ratio


def _dist(p, a, b):
    ab = b - a
    l2 = ab.length_squared
    if l2 < 1e-12:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / l2))
    return (p - (a + ab * t)).length


def main() -> int:
    out, json_out, side, ratio = _args()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-")))
    body = max([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500
                and not o.name.startswith("WGT-")], key=lambda o: len(o.data.vertices))
    mw = arm.matrix_world
    bones = {b.name: (mw @ b.head_local, mw @ b.tail_local)
             for b in arm.data.bones
             if b.name.startswith("DEF-") and b.name[4:].split(".")[0] in ARM_BASES
             and b.name.endswith("." + side)}
    gi = {g.index: g.name for g in body.vertex_groups}
    edges = [(e.vertices[0], e.vertices[1]) for e in body.data.edges]
    labels = component_labels(len(body.data.vertices), edges)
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
        adj = {i: [] for i in vs}
        for e in body.data.edges:
            a, b = e.vertices
            if a in adj and b in adj:
                adj[a].append(b)
                adj[b].append(a)
        for _ in range(6):
            NW = {}
            for i in vs:
                nb = adj[i]
                if not nb:
                    NW[i] = W[i]
                    continue
                acc = {}
                for u in nb:
                    for n2, w2 in W[u].items():
                        acc[n2] = acc.get(n2, 0.0) + w2
                for n2 in acc:
                    acc[n2] /= len(nb)
                NW[i] = {n2: 0.5 * W[i].get(n2, 0.0) + 0.5 * acc.get(n2, 0.0)
                         for n2 in set(acc) | set(W[i])}
            W = NW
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
        Path(json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
