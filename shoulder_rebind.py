# -*- coding: utf-8 -*-
"""shoulder_rebind.py — 袖窿带按骨距重绑（只改躯干上距缝 ≤band 的一圈，臂侧不动）。

    blender -b x.blend --python shoulder_rebind.py -- \
        --band 8 --sigma 20 --out x_rebind.blend [--dry]

为什么（ADR §二十.59）：肩缝 81mm 的主因是 body 袖窿沿被绑去了 spine.002/.003（下胸/腰），
而缝点最近骨是 DEF-shoulder（189/323）。这里只对 body 上距缝 ≤8mm 的顶点，
按「到 shoulder / spine.005 / spine.006 的骨段距离」重写权重（σ=20mm，top4），
臂侧与 body 的其余部分一律不动。

判据不是「看起来对」，而是随后 chain_gate 的两个数：肩缝 gap 与 body p99.9。
"""
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

BONES = ["DEF-shoulder", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"band": 8.0, "sigma": 20.0, "out": "rebind.blend", "dry": False,
         "grid": 1e-4, "body": "body", "arms": "arm_L,arm_R"}
    i = 0
    while i < len(argv):
        if argv[i] in ("--out", "--body", "--arms"):
            o[argv[i][2:]] = argv[i + 1]; i += 2
        elif argv[i] == "--band":
            o["band"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--sigma":
            o["sigma"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--grid":
            o["grid"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--dry":
            o["dry"] = True; i += 1
        else:
            i += 1
    return o


__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def main():
    o = parse_argv()
    arm = max([a for a in bpy.data.objects if a.type == "ARMATURE"],
              key=lambda a: sum(1 for m in bpy.data.objects if m.type == "MESH" and m.parent == a))
    body = bpy.data.objects[o["body"]]
    arms = [bpy.data.objects[n] for n in o["arms"].split(",") if n in bpy.data.objects]

    segs = {}
    for pref in BONES:
        for bb in arm.data.bones:
            if bb.name.startswith(pref) and (".L" in bb.name or ".R" in bb.name
                                             or bb.name == pref):
                segs[bb.name] = (arm.matrix_world @ bb.head_local, arm.matrix_world @ bb.tail_local)
    print("REBIND 骨段 %s" % sorted(segs))

    mw = body.matrix_world
    bp = np.array([(mw @ v.co)[:] for v in body.data.vertices])
    ap = np.concatenate([np.array([(a.matrix_world @ v.co)[:] for v in a.data.vertices]) for a in arms])
    key_b = np.round(bp / o["grid"]).astype(np.int64)
    key_a = np.round(ap / o["grid"]).astype(np.int64)
    # 缝点 = body 顶点里与任一臂顶点网格重合的那些（用 set 精确比对，
    # 之前用 np.isin + 结构化 view 匹配失败但「看起来成功」，导致带选错、缝不动）
    arm_keys = {tuple(k) for k in key_a.tolist()}
    hit = np.array([tuple(k) in arm_keys for k in key_b.tolist()])
    seam_pts = bp[hit]
    # 带 = 距任一缝点 ≤ band 的 body 顶点
    d = np.linalg.norm(bp[:, None, :] - seam_pts[None, :, :], axis=2).min(1) if len(seam_pts) else np.zeros(len(bp))
    band = np.where(d * 1000.0 <= o["band"])[0]
    print("REBIND 缝点 %d｜带内顶点 %d（≤%.0fmm）" % (int(hit.sum()), len(band), o["band"]))

    g = {vg.index: vg.name for vg in body.vertex_groups}
    names = {vg.name for vg in body.vertex_groups}
    for pref in BONES:
        for bn in segs:
            if bn not in names:
                body.vertex_groups.new(name=bn)

    sigma = o["sigma"] / 1000.0
    touched = 0
    for vi in band:
        p = Vector(bp[vi].tolist())
        cand = {}
        for bn, (h, t) in segs.items():
            if bn.endswith(".L") and p.x < 0:
                continue                      # 左侧骨只管 +x（本 rig L=+x，§二十.59 骨位）
            if bn.endswith(".R") and p.x > 0:
                continue
            dd = seg_dist(p, h, t)
            cand[bn] = float(np.exp(-(dd / sigma) ** 2))
        cand = dict(sorted(cand.items(), key=lambda t: -t[1])[:4])
        s = sum(cand.values())
        if s <= 0:
            continue
        cand = {k: v / s for k, v in cand.items()}
        v = body.data.vertices[vi]
        for gi in [x.group for x in v.groups]:
            body.vertex_groups[gi].remove([int(vi)])
        for bn, wt in cand.items():
            body.vertex_groups[bn].add([int(vi)], wt, "REPLACE")
        touched += 1
    print("REBIND 改写 %d 顶点｜σ %.0fmm" % (touched, o["sigma"]))
    if not o["dry"]:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(o["out"]).resolve()))
        print("REBIND -> %s" % Path(o["out"]).resolve())


if __name__ == "__main__":
    main()
