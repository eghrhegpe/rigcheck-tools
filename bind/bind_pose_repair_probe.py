# -*- coding: utf-8 -*-
"""独立实验入口：最坏姿态证据 → 局部权重修复候选 → 优化集/留出集复测 → 接受或回滚。

    blender -b 02_reheat.blend -P bind/bind_pose_repair_probe.py -- \
        --bone DEF-upper_arm.L --x=-60,60,30 --z=-60,60,30 \
        --refine 12 --refine-mode risk --out-report /tmp/pose_repair.json

不接入 bind_flow / bind_weight_select：固定网格正式判词保持原样。候选只改最坏网格件的
局部权重（最坏边端点的 N 跳邻域），随后必须同时复测：
  1) 生成证据的同一优化姿态集；
  2) 未参与候选生成的留出交错姿态集（默认 x/z ±15°,±45°）。
只有目标类最坏 p99.9 下降、留出集不退化且没有新增失败类别时才接受，否则报告 rollback。
"""
import argparse
import os
import sys

import bpy
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import pose_sweep as ps  # noqa: E402
from bind.bind_weight_repair import apply_local_weights, smooth_local_weights  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from core import rig_profile as rp  # noqa: E402


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="", help="骨架名；默认取第一条 ARMATURE")
    ap.add_argument("--bone", required=True)
    ap.add_argument("--x", default="-60,60,30")
    ap.add_argument("--z", default="-60,60,30")
    ap.add_argument("--refine", type=int, default=12)
    ap.add_argument("--refine-mode", default="risk", choices=["legacy", "v1", "risk", "v2", "uniform"])
    ap.add_argument("--target-class", default="", choices=["", "skin", "hair", "cloth"])
    ap.add_argument("--region-hops", type=int, default=2)
    ap.add_argument("--top-edges", type=int, default=5)
    ap.add_argument("--smooth-iters", type=int, default=2)
    ap.add_argument("--smooth-factor", type=float, default=0.5)
    ap.add_argument("--protect-boundary", action="store_true")
    ap.add_argument("--held-step", type=float, default=30.0)
    ap.add_argument("--accept-tol", type=float, default=0.01)
    ap.add_argument("--out-report", required=True)
    ap.add_argument("--out-blend", default="")
    return ap.parse_args(_argv())


def _weights(ob):
    gi = {g.index: g.name for g in ob.vertex_groups}
    out = []
    for v in ob.data.vertices:
        acc = {}
        for g in v.groups:
            if g.weight > 1e-6:
                acc[gi[g.group]] = float(g.weight)
        out.append(acc)
    return out


def _set_weights(ob, weights):
    existing = {g.name: g for g in ob.vertex_groups}
    for bn in sorted({bn for w in weights for bn, val in w.items() if val > 1e-8}):
        if bn not in existing:
            existing[bn] = ob.vertex_groups.new(name=bn)
    all_idx = list(range(len(ob.data.vertices)))
    for vg in list(ob.vertex_groups):
        vg.remove(all_idx)
    for i, w in enumerate(weights):
        for bn, val in w.items():
            if val > 1e-6:
                existing[bn].add([i], float(val), "REPLACE")
    ob.data.update()


def _neighbors(ob):
    adj = [[] for _ in range(len(ob.data.vertices))]
    for e in ob.data.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        adj[a].append(b)
        adj[b].append(a)
    return [sorted(set(x)) for x in adj]


def _seed_vertices(arm, ob, bone, ax, az, top_n=5):
    """在该最坏姿态下取该件边长比最大的若干条原始边端点作为修复种子。"""
    ps._clear(arm)
    rest = ps._co(ob)
    e = np.array([x.vertices[:] for x in ob.data.edges], dtype=np.int64)
    se = e[ps.mm.keep_mask(np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1))]
    base = np.linalg.norm(rest[se[:, 0]] - rest[se[:, 1]], axis=1)
    if not ps._pose2(arm, bone, ax, az):
        return []
    cur = ps._co(ob)
    ratio = np.linalg.norm(cur[se[:, 0]] - cur[se[:, 1]], axis=1) / base
    order = np.argsort(ratio)[::-1][:max(1, int(top_n))]
    seeds = set()
    for i in order:
        seeds.add(int(se[i, 0]))
        seeds.add(int(se[i, 1]))
    return sorted(seeds)


def _region(seeds, neighbors, hops):
    reg = set(int(i) for i in seeds)
    frontier = set(reg)
    for _ in range(max(0, int(hops))):
        nxt = set()
        for i in frontier:
            for j in neighbors[i]:
                if j not in reg:
                    nxt.add(j)
        reg |= nxt
        frontier = nxt
        if not frontier:
            break
    return sorted(reg)


def _p999(worst, klass):
    w = worst.get(klass) if worst else None
    return float(w["p999"]) if w else 0.0


def _flat_worst(rows):
    out = {}
    for c in ("skin", "hair", "cloth"):
        best = None
        for r in rows:
            if r.get("class") != c:
                continue
            if best is None or r.get("p999", 0.0) > best.get("p999", 0.0):
                best = r
        out[c] = float(best.get("p999", 0.0)) if best else 0.0
    return out


def main():
    o = _parse()
    arm = bpy.data.objects.get(o.arm) if o.arm else next(x for x in bpy.data.objects if x.type == "ARMATURE")
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    xs = ps.parse_range(o.x, (-60, 60, 30))
    zs = ps.parse_range(o.z, (-60, 60, 30))
    limits = {"skin": rp.ACCEPT_STRETCH_SKIN, "hair": rp.ACCEPT_STRETCH_HAIR,
              "cloth": rp.ACCEPT_STRETCH_CLOTH}
    ps._clear(arm)
    rows0 = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=o.refine, refine_mode=o.refine_mode,
                     limits=limits)
    worst0, verdict0 = ps.verdict(rows0, limits)
    target = o.target_class or next((c for c in ("skin", "hair", "cloth") if worst0.get(c)), "cloth")
    w0 = worst0.get(target) or {}
    part = w0.get("part")
    ob = bpy.data.objects.get(part)
    if ob is None or ob.type != "MESH":
        write_json(o.out_report, {"accepted": False, "rolled_back": True,
                                  "reason": "no target part", "target_class": target})
        print("POSE-REPAIR 无目标件，拒绝")
        return 2
    seeds = _seed_vertices(arm, ob, w0["bone"], w0["x"], w0["z"], o.top_edges)
    nb = _neighbors(ob)
    region = _region(seeds, nb, o.region_hops)
    old_w = _weights(ob)
    new_w = smooth_local_weights(old_w, nb, region, iterations=o.smooth_iters,
                                 factor=o.smooth_factor,
                                 protect_boundary=o.protect_boundary)
    changed = sum(1 for i in range(len(old_w))
                  if any(abs(old_w[i].get(k, 0.0) - new_w[i].get(k, 0.0)) > 1e-7
                         for k in set(old_w[i]) | set(new_w[i])))
    held_step = float(o.held_step)
    held_x = [v for v in np.arange(xs[0] + held_step / 2.0, xs[-1], held_step).tolist()]
    held_z = [v for v in np.arange(zs[0] + held_step / 2.0, zs[-1], held_step).tolist()]
    if not held_x or not held_z:
        held_x, held_z = xs, zs
    held0 = ps.sweep(arm, meshes, [o.bone], held_x, held_z, limits=limits)
    hw0, hv0 = ps.verdict(held0, limits)
    _set_weights(ob, apply_local_weights(old_w, region, new_w))
    ps._flush()
    rows1 = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=o.refine, refine_mode=o.refine_mode,
                     limits=limits)
    worst1, verdict1 = ps.verdict(rows1, limits)
    held1 = ps.sweep(arm, meshes, [o.bone], held_x, held_z, limits=limits)
    hw1, hv1 = ps.verdict(held1, limits)
    p0, p1 = _p999(worst0, target), _p999(worst1, target)
    hp0, hp1 = _p999(hw0, target), _p999(hw1, target)
    f0, f1 = _flat_worst(rows0), _flat_worst(rows1)
    hf0, hf1 = _flat_worst(held0), _flat_worst(held1)
    tol = float(o.accept_tol)
    regress = []
    for c in ("skin", "hair", "cloth"):
        if f1[c] > f0[c] * (1.0 + tol) + 1e-9:
            regress.append("optimized:%s %.3f->%.3f" % (c, f0[c], f1[c]))
        if hf1[c] > hf0[c] * (1.0 + tol) + 1e-9:
            regress.append("heldout:%s %.3f->%.3f" % (c, hf0[c], hf1[c]))
    improved = p1 < p0 * (1.0 - 5e-4)
    accepted = bool(improved and not regress and verdict1 == verdict0)
    rep = {
        "accepted": accepted, "rolled_back": not accepted,
        "target_class": target, "target_part": part,
        "worst_pose": {"bone": w0.get("bone"), "x": w0.get("x"), "z": w0.get("z")},
        "region_seeds": len(seeds), "region_vertices": len(region),
        "changed_vertices": changed,
        "optimized": {"before_p999": p0, "after_p999": p1,
                      "baseline": f0, "candidate": f1,
                      "verdict_before": verdict0, "verdict_after": verdict1},
        "heldout": {"xs": held_x, "zs": held_z,
                    "before_p999": hp0, "after_p999": hp1,
                    "baseline": hf0, "candidate": hf1,
                    "verdict_before": hv0, "verdict_after": hv1},
        "regressions": regress,
    }
    if accepted and o.out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=o.out_blend)
        rep["out_blend"] = o.out_blend
    if not accepted:
        _set_weights(ob, old_w)  # 内存回滚（未落盘）
    write_json(o.out_report, rep)
    print("POSE-REPAIR %s %s/%s region=%d changed=%d p999 %.3f→%.3f held %.3f→%.3f verdict %s→%s"
          % ("ACCEPT" if accepted else "ROLLBACK", target, part, len(region), changed,
             p0, p1, hp0, hp1, verdict0, verdict1))
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
