# -*- coding: utf-8 -*-
"""seam_bone_audit.py — 切缝贴着哪根骨？判断「谁没跟上」用骨位而不是猜。

    blender -b x.blend --python seam_bone_audit.py -- [--pair "arm_L|body,arm_R|body"] [--out r.json]

回答三个问题（ADR §二十.59）：
  1. 缝上的顶点离各候选骨段多远（shoulder / upper_arm / spine.004-006）；
  2. 两侧各自的 **主导骨** 是什么；
  3. 主导骨 == 最近骨 吗？不相等的那一侧，才算「没跟上骨位」的一方。
"""
import os, tempfile
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

CAND = ["DEF-shoulder", "DEF-upper_arm", "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    return spec(defaults={'pair': 'arm_L|body,arm_R|body', 'out': 'seam_bone_audit.json', 'grid': 0.0001}, options={'pair': 'pair', 'out': 'out', 'grid': 'grid'}, casts={'grid': float})


from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）
from proc_io import write_json  # noqa: E402


def main():
    o = parse_argv()
    bpy.ops.export_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "sba.glb"), export_format="GLB", export_skins=True,
                              export_all_influences=False, export_materials="NONE",
                              use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "sba.glb"))
    arm = max([a for a in bpy.data.objects if a.type == "ARMATURE"],
              key=lambda a: sum(1 for m in bpy.data.objects if m.type == "MESH" and m.parent == a))
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm]
    names = [m.name for m in meshes]

    segs = {}
    for cn in CAND:
        # 前缀要展开 **两侧**（之前 .L 短路了 .R，右侧点全被拿去跟左肩比距离 → 104mm 假值）
        for bb in [x for x in arm.data.bones if x.name.startswith(cn)]:
            if ".L" in bb.name or ".R" in bb.name or bb.name == cn:
                mw = arm.matrix_world
                segs[bb.name] = (mw @ bb.head_local, mw @ bb.tail_local)

    W = []
    for m in meshes:
        g = {vg.index: vg.name for vg in m.vertex_groups}
        W.append([{g[x.group]: x.weight for x in v.groups if x.weight > 0}
                  for v in m.data.vertices])

    P = np.concatenate([np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices]) for m in meshes])
    owner = np.concatenate([np.full(len(m.data.vertices), k) for k, m in enumerate(meshes)])
    off = np.concatenate([[0], np.cumsum([len(m.data.vertices) for m in meshes])])
    key = np.round(P / o["grid"]).astype(np.int64)
    order = np.lexsort((key[:, 2], key[:, 1], key[:, 0]))
    ks, idx = key[order], order
    pr = np.where(np.all(ks[1:] == ks[:-1], axis=1))[0]
    a, b = idx[pr], idx[pr + 1]
    keep = owner[a] != owner[b]
    a, b = a[keep], b[keep]

    def wof(g):
        k = int(np.searchsorted(off, g, side="right") - 1)
        return W[k][g - off[k]]

    want = {tuple(sorted(x.split("|"))) for x in o["pair"].split(",") if x.strip()}
    rows = []
    for i, j in zip(a.tolist(), b.tolist()):
        ka, kb = int(owner[i]), int(owner[j])
        if tuple(sorted((names[ka], names[kb]))) not in want:
            continue
        p = Vector(P[i].tolist())
        d = {bn: round(seg_dist(p, h, t) * 1000, 1) for bn, (h, t) in segs.items()}
        nearest = min(d, key=d.get)
        wa, wb = wof(i), wof(j)
        top = lambda w: sorted(w.items(), key=lambda t: -t[1])[:3]
        rows.append({"part_a": names[ka], "part_b": names[kb],
                     "pos": [round(float(v), 3) for v in P[i]],
                     "dist_mm": d, "nearest": nearest,
                     "a_top": [[k_, round(v, 3)] for k_, v in top(wa)],
                     "b_top": [[k_, round(v, 3)] for k_, v in top(wb)]})

    def side_stats(doms):
        c = {}
        for r, key_ in doms:
            c[key_] = c.get(key_, 0) + 1
        return c

    A = [(r, r["a_top"][0][0] if r["a_top"] else "-") for r in rows]
    B = [(r, r["b_top"][0][0] if r["b_top"] else "-") for r in rows]
    print("SEAMBONE 对数 %d（%s）" % (len(rows), o["pair"]))
    print("SEAMBONE 最近骨分布", side_stats([(r, r["nearest"]) for r in rows]))
    print("SEAMBONE a 侧主导", side_stats(A))
    print("SEAMBONE b 侧主导", side_stats(B))
    mism = [r for r in rows
            if r["a_top"] and r["b_top"]
            and (r["a_top"][0][0] != r["nearest"] or r["b_top"][0][0] != r["nearest"])]
    print("SEAMBONE 与最近骨不一致的对 %d / %d" % (len(mism), len(rows)))
    for r in rows[:5]:
        print("SEAMBONE %-8s %-8s pos %s dist %s a %s b %s"
              % (r["part_a"], r["part_b"], r["pos"], r["dist_mm"], r["a_top"], r["b_top"]))

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, {"pair": o["pair"], "n": len(rows),
                   "nearest": side_stats([(r, r["nearest"]) for r in rows]),
                   "a_dom": side_stats(A), "b_dom": side_stats(B),
                   "mismatch": len(mism), "rows": rows}, indent=1)


if __name__ == "__main__":
    main()
