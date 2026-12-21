# -*- coding: utf-8 -*-
"""B 层挑战夹具：在真实网格内存副本上注入可控局部权重缺陷并比较搜索策略。

    blender -b fk_v3_defnames.blend -P bind/pose_sweep_injected_probe.py -- \
        --bone DEF-upper_arm.L --count 20 --out /tmp/injected.json

只修改当前 Blender 会话内存中的顶点组，不保存 blend、不污染原始资产；每个夹具
评估后立即恢复原始权重。缺陷类型：局部连通区域把原权重按强度让给非目标骨
（跨关节/对侧/躯干/头），构造固定网格可能漏检的局部权重错误。
"""
import argparse
import os
import sys
import time

import bpy
import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from core import pose_sweep as ps  # noqa: E402
from core import bind_scope as _bs  # noqa: E402
from core import rig_profile as rp  # noqa: E402
from rigcheck_util import write_json  # noqa: E402


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="")
    ap.add_argument("--mesh", default="")
    ap.add_argument("--bone", default="DEF-upper_arm.L")
    ap.add_argument("--count", type=int, default=20)
    ap.add_argument("--patch-verts", type=int, default=30)
    ap.add_argument("--ref-step", type=float, default=10.0)
    ap.add_argument("--refine", type=int, default=12)
    ap.add_argument("--out", required=True)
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


def _patch(adj, seed, n):
    seen = {seed}
    queue = [seed]
    qi = 0
    while qi < len(queue) and len(seen) < n:
        i = queue[qi]
        qi += 1
        for j in adj[i]:
            if j not in seen:
                seen.add(j)
                queue.append(j)
                if len(seen) >= n:
                    break
    return sorted(seen)


def _inject(old, patch, wrong, strength):
    out = [dict(w) for w in old]
    for i in patch:
        w = out[i]
        if not w:
            continue
        scaled = {k: v * (1.0 - strength) for k, v in w.items()}
        scaled[wrong] = scaled.get(wrong, 0.0) + strength
        s = sum(v for v in scaled.values() if v > 1e-12)
        if s > 0:
            out[i] = {k: v / s for k, v in scaled.items() if v > 1e-12}
    return out


def _worst_p999(rows, limits):
    w, v = ps.verdict(rows, limits)
    out = {}
    for c in ("skin", "hair", "cloth"):
        row = w.get(c)
        out[c] = {"p999": float(row["p999"]), "x": float(row["x"]), "z": float(row["z"])} if row else None
    return out, v


def main():
    o = _parse()
    arm, meshes = ps.select_arm_meshes(bpy.data.objects)
    if o.arm:
        arm = bpy.data.objects[o.arm]
        meshes = _bs.meshes_for_arm(list(bpy.data.objects), arm) or meshes
    ob = bpy.data.objects.get(o.mesh) if o.mesh else max(meshes, key=lambda x: len(x.data.vertices))
    adj = _neighbors(ob)
    old_w = _weights(ob)
    ps._clear(arm)
    co = ps._co(ob)
    bmin, bmax = co.min(axis=0), co.max(axis=0)
    xs = [-60, -30, 0, 30, 60]
    ref_step = float(o.ref_step)
    # 参考网格：覆盖 [-60,60] 的等距网格（不含原点）
    ref_n = int(round(120.0 / ref_step))
    rxs = [round(-60.0 + i * ref_step, 6) for i in range(ref_n + 1)]
    limits = {"skin": rp.ACCEPT_STRETCH_SKIN, "hair": rp.ACCEPT_STRETCH_HAIR,
              "cloth": rp.ACCEPT_STRETCH_CLOTH}
    # 错误骨必须与目标骨无父子/祖孙关系：父子骨在单关节旋转下刚性跟随目标骨，
    # 把权重让给它们不会产生任何几何差异（不是缺陷夹具，只是空操作）。
    tbone = arm.data.bones.get(o.bone)
    rel = set()
    if tbone is not None:
        p = tbone.parent
        while p is not None:
            rel.add(p.name)
            p = p.parent
        stack = list(tbone.children)
        while stack:
            c = stack.pop()
            rel.add(c.name)
            stack.extend(c.children)
    def_blocks = [b.name for b in arm.data.bones
                  if b.name.startswith("DEF") and b.name != o.bone and b.name not in rel]
    preferred = [b for b in ("DEF-spine", "DEF-spine.002", "DEF-spine.006", "DEF-head",
                             "DEF-thigh.L", "DEF-thigh.R", "DEF-upper_arm.R",
                             "DEF-upper_arm.L", "DEF-foot.L") if b in def_blocks]
    wrongs = preferred or def_blocks
    if not wrongs:
        raise SystemExit("没有与目标骨独立的错误骨可用: %s" % o.bone)
    # 只在目标骨有实际权重的区域取种子：缺陷必须能被目标骨旋转观察到。
    # 用最远点采样让 20 个夹具分散在袖子/衣摆等不同位置，而不是堆在一个角落。
    cand = np.where(np.array([w.get(o.bone, 0.0) for w in old_w]) > 0.05)[0]
    if len(cand) == 0:
        cand = np.arange(len(old_w))
    wco = co[cand]
    seeds = [int(cand[int(np.argmax([old_w[i].get(o.bone, 0.0) for i in cand]))])]
    dmin = np.sum((wco - co[seeds[0]]) ** 2, axis=1)
    while len(seeds) < max(1, int(o.count)) and len(seeds) < len(cand):
        j = int(np.argmax(dmin))
        seeds.append(int(cand[j]))
        dmin = np.minimum(dmin, np.sum((wco - co[cand[j]]) ** 2, axis=1))
    results = []
    t0 = time.perf_counter()
    for idx in range(max(0, int(o.count))):
        seed = seeds[idx % len(seeds)]
        patch = _patch(adj, seed, max(8, int(o.patch_verts)))
        wrong = wrongs[idx % len(wrongs)]
        strength = (0.12, 0.20, 0.30, 0.42, 0.55)[idx % 5]
        new_w = _inject(old_w, patch, wrong, strength)
        _set_weights(ob, new_w)
        ps._flush()
        rec = {"id": idx, "wrong_bone": wrong, "strength": strength,
               "patch_verts": len(patch), "seed_vertex": seed}
        try:
            coarse_rows = ps.sweep(arm, meshes, [o.bone], xs, xs, limits=limits)
            cw, cv = _worst_p999(coarse_rows, limits)
            rec["coarse"] = {"worst": cw, "verdict": cv}
            for mode in ("risk", "sobol", "direct"):
                rows = ps.sweep(arm, meshes, [o.bone], xs, xs, refine=o.refine,
                                refine_mode=mode, limits=limits)
                wm, vm = _worst_p999(rows, limits)
                rec[mode] = {"worst": wm, "verdict": vm}
            ref_rows = ps.sweep(arm, meshes, [o.bone], rxs, rxs, limits=limits)
            rw, rv = _worst_p999(ref_rows, limits)
            rec["reference"] = {"worst": rw, "verdict": rv, "step": ref_step,
                                "poses": len(rxs) * len(rxs) - 1}
            # 最高风险类别（按相对阈值）与捕获率 / 新失败类别
            cls_best = max(("skin", "hair", "cloth"),
                           key=lambda c: (rw[c]["p999"] / limits[c]) if rw[c] else -1.0)
            rec["focus_class"] = cls_best
            rpval = rw[cls_best]["p999"] if rw[cls_best] else 0.0
            rec["focus_reference_p999"] = rpval
            rec["focus_ref_interior"] = bool(rw[cls_best] and
                                             rw[cls_best]["x"] not in xs and
                                             rw[cls_best]["z"] not in xs)
            for mode in ("coarse", "risk", "sobol", "direct"):
                val = rec[mode]["worst"][cls_best]["p999"] if rec[mode]["worst"][cls_best] else 0.0
                rec["%s_R" % mode] = round(val / rpval, 4) if rpval > 0 else None
            rec["coarse_miss_ref_fail"] = bool(rw[cls_best] and
                                               rw[cls_best]["p999"] > limits[cls_best] and
                                               (rec["coarse"]["worst"][cls_best] or {}).get("p999", 0.0)
                                               <= limits[cls_best])
            rec["new_fail_classes"] = {
                m: [c for c in ("skin", "hair", "cloth")
                    if (rec[m]["worst"][c] or {}).get("p999", 0.0) > limits[c] and
                    (rec["coarse"]["worst"][c] or {}).get("p999", 0.0) <= limits[c]]
                for m in ("risk", "sobol", "direct")}
        finally:
            _set_weights(ob, old_w)
            ps._flush()
        results.append(rec)
    summary = {"n_fixtures": len(results),
               "reference_step": ref_step,
               "elapsed_s": round(time.perf_counter() - t0, 2),
               "interior_ref_count": sum(1 for r in results if r.get("focus_ref_interior")),
               "coarse_miss_count": sum(1 for r in results if r.get("coarse_miss_ref_fail")),
               "new_fail_counts": {m: sum(1 for r in results
                                          if (r.get("new_fail_classes") or {}).get(m))
                                   for m in ("risk", "sobol", "direct")},
               "mean_capture_R": {}}
    for m in ("coarse", "risk", "sobol", "direct"):
        vals = [r["%s_R" % m] for r in results if r.get("%s_R" % m) is not None]
        summary["mean_capture_R"][m] = round(sum(vals) / len(vals), 4) if vals else None
    write_json(o.out, {"tool": "pose_sweep_injected_probe", "bone": o.bone,
                       "mesh": ob.name, "summary": summary, "results": results})
    print("INJECTED n=%d interior_ref=%d coarse_miss=%d new_fail=%s meanR=%s elapsed=%.1fs"
          % (summary["n_fixtures"], summary["interior_ref_count"], summary["coarse_miss_count"],
             summary["new_fail_counts"], summary["mean_capture_R"], summary["elapsed_s"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
