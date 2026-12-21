# -*- coding: utf-8 -*-
"""独立实验入口：最坏姿态证据 → 局部权重修复候选 → 优化集/留出集复测 → 接受或回滚。

    blender -b 02_reheat.blend -P bind/bind_pose_repair_probe.py -- \
        --bone DEF-upper_arm.L --x=-60,60,30 --z=-60,60,30 \
        --refine 12 --refine-mode risk --out-report /tmp/pose_repair.json

不接入 bind_flow / bind_weight_select：固定网格正式判词保持原样。候选只改最坏网格件的
局部权重（最坏边端点的 N 跳邻域），覆盖 R0 不修改 / R1 局部平滑 / R2 多强度平滑 /
R3 局部骨骼权重重分配 / R4 保边界平滑 / R5 约束混合；随后同时复测：
  1) 生成证据的同一优化姿态集；
  2) 未参与候选生成的留出交错姿态集（x/z ±15°,±45°）；
  3) 最终独立盲测集（半格偏移 ±7.5° 起，不用于候选排序）。
只有目标类最坏 p99.9 下降、留出/盲测不退化且没有新增失败类别时才接受，否则报告 rollback。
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
from core import bind_scope as _bs  # noqa: E402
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
    ap.add_argument("--blind-step", type=float, default=15.0)
    ap.add_argument("--candidates", default="R0,R1,R2,R3,R4,R5")
    ap.add_argument("--out-report", required=True)
    ap.add_argument("--out-blend", default="")
    ap.add_argument("--shotdir", default="", help="可选：最坏姿态修复前/后热边截图输出目录")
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


def _norm(w):
    s = sum(v for v in w.values() if v > 1e-12)
    if s <= 1e-12:
        return {}
    return {k: v / s for k, v in w.items() if v > 1e-12}


def _redistribute_weights(weights, neighbors, region, bone, strength):
    """R3：把目标骨在修复区内的权重按比例让给邻居平均（不凭空造新骨）。"""
    out = [dict(w) for w in weights]
    a = max(0.0, min(1.0, float(strength)))
    n = len(out)
    for i in region:
        w = dict(out[i])
        if i < 0 or i >= n or bone not in w:
            continue
        removed = w.get(bone, 0.0) * a
        if removed <= 1e-9:
            continue
        w[bone] = max(0.0, w.get(bone, 0.0) - removed)
        acc = {}
        cnt = 0
        for j in neighbors[i]:
            wj = weights[j] if j < len(weights) else {}
            if wj:
                cnt += 1
                for k, v in wj.items():
                    if k != bone and v > 1e-9:
                        acc[k] = acc.get(k, 0.0) + v
        if not cnt or not acc:
            out[i] = _norm(w)
            continue
        for k, v in _norm({k: v / cnt for k, v in acc.items()}).items():
            w[k] = w.get(k, 0.0) + removed * v
        out[i] = _norm(w)
    return out


def _blend_weights(old, target, alpha):
    a = max(0.0, min(1.0, float(alpha)))
    out = []
    for w0, w1 in zip(old, target):
        merged = {}
        for k in set(w0) | set(w1):
            merged[k] = (1.0 - a) * w0.get(k, 0.0) + a * w1.get(k, 0.0)
        out.append(_norm(merged))
    return out


def _dominant_bone(weights, region):
    """修复区内总权重最大的骨（比最坏行 bone 更贴近实际支配变形的权重）。"""
    acc = {}
    for i in region:
        if 0 <= i < len(weights):
            for k, v in weights[i].items():
                acc[k] = acc.get(k, 0.0) + v
    return max(acc, key=acc.get) if acc else ""


def _candidate_map(old_w, nb, region, worst_bone, requested):
    out = {}
    dom = _dominant_bone(old_w, region)
    r3_bone = dom or worst_bone
    names = [x.strip().upper() for x in requested.split(",") if x.strip()]
    for name in names:
        if name == "R0":
            out[name] = [dict(w) for w in old_w]
        elif name == "R1":
            out[name] = smooth_local_weights(old_w, nb, region, iterations=2, factor=0.5)
        elif name == "R2":
            for fac, it in ((0.2, 1), (0.35, 2), (0.65, 2)):
                out["R2_f%.2f_i%d" % (fac, it)] = smooth_local_weights(
                    old_w, nb, region, iterations=it, factor=fac)
        elif name == "R3":
            for st in (0.25, 0.5):
                out["R3_s%.2f" % st] = _redistribute_weights(
                    old_w, nb, region, r3_bone, st)
        elif name == "R4":
            for fac, it in ((0.3, 1), (0.5, 2)):
                out["R4_f%.2f_i%d" % (fac, it)] = smooth_local_weights(
                    old_w, nb, region, iterations=it, factor=fac, protect_boundary=True)
        elif name == "R5":
            base = smooth_local_weights(old_w, nb, region, iterations=2,
                                        factor=0.3, protect_boundary=True)
            for alpha in (0.35, 0.6):
                out["R5_a%.2f" % alpha] = _blend_weights(old_w, base, alpha)
    return out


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


def _worst_row(rows, klass):
    best = None
    for r in rows:
        if r.get("class") != klass:
            continue
        if best is None or r.get("p999", 0.0) > best.get("p999", 0.0):
            best = r
    return best or {}


def _changed_count(old_w, new_w):
    return sum(1 for i in range(len(old_w))
               if any(abs(old_w[i].get(k, 0.0) - new_w[i].get(k, 0.0)) > 1e-7
                      for k in set(old_w[i]) | set(new_w[i])))


def main():
    o = _parse()
    arm, meshes = ps.select_arm_meshes(bpy.data.objects)
    if o.arm:
        arm = bpy.data.objects[o.arm]
        meshes = _bs.meshes_for_arm(list(bpy.data.objects), arm) or meshes
    xs = ps.parse_range(o.x, (-60, 60, 30))
    zs = ps.parse_range(o.z, (-60, 60, 30))
    limits = {"skin": rp.ACCEPT_STRETCH_SKIN, "hair": rp.ACCEPT_STRETCH_HAIR,
              "cloth": rp.ACCEPT_STRETCH_CLOTH}
    ps._clear(arm)
    rows0 = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=o.refine,
                     refine_mode=o.refine_mode, limits=limits)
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
    base_f = _flat_worst(rows0)
    base_row = _worst_row(rows0, target)
    p0 = float(base_row.get("p999", 0.0))
    # 留出集（±15°,±45°）与最终盲测集（半格偏移，不参与候选排序）
    held_step = float(o.held_step)
    held_x = [v for v in np.arange(xs[0] + held_step / 2.0, xs[-1], held_step).tolist()]
    held_z = [v for v in np.arange(zs[0] + held_step / 2.0, zs[-1], held_step).tolist()]
    if not held_x or not held_z:
        held_x, held_z = xs, zs
    bstep = float(o.blind_step)
    bx0 = xs[0] + bstep / 2.0
    bz0 = zs[0] + bstep / 2.0
    blind_x = [round(bx0 + i * bstep, 6) for i in range(int((xs[-1] - bx0) / bstep) + 1)]
    blind_z = [round(bz0 + j * bstep, 6) for j in range(int((zs[-1] - bz0) / bstep) + 1)]
    if blind_x and blind_x[-1] > xs[-1]:
        blind_x.pop()
    if blind_z and blind_z[-1] > zs[-1]:
        blind_z.pop()
    if not blind_x or not blind_z:
        blind_x, blind_z = held_x, held_z
    held0 = ps.sweep(arm, meshes, [o.bone], held_x, held_z, limits=limits)
    hw0, hv0 = ps.verdict(held0, limits)
    blind0 = ps.sweep(arm, meshes, [o.bone], blind_x, blind_z, limits=limits)
    bw0, bv0 = ps.verdict(blind0, limits)
    hp0 = _p999(hw0, target)
    bp0 = _p999(bw0, target)
    hf0, bf0 = _flat_worst(held0), _flat_worst(blind0)
    cands = _candidate_map(old_w, nb, region, w0.get("bone", ""), o.candidates)
    tol = float(o.accept_tol)
    trials = {}
    best_name = None
    best_metric = None
    for name, weights in cands.items():
        _set_weights(ob, weights if name != "R0" else old_w)
        ps._flush()
        if name == "R0":
            rows = rows0
        else:
            rows = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=o.refine,
                            refine_mode=o.refine_mode, limits=limits)
        w_i, v_i = ps.verdict(rows, limits)
        f_i = _flat_worst(rows)
        p_i = _p999(w_i, target)
        row_i = _worst_row(rows, target)
        # 只按优化集筛选候选，不拿留出/盲测调参；过滤目标类尖刺/绝对伸长恶化。
        regress_i = []
        for c in ("skin", "hair", "cloth"):
            if f_i[c] > base_f[c] * (1.0 + tol) + 1e-9:
                regress_i.append("optimized:%s %.3f->%.3f" % (c, base_f[c], f_i[c]))
        if float(row_i.get("spike_rate", 0.0)) > float(base_row.get("spike_rate", 0.0)) * 1.1 + 1e-9:
            regress_i.append("spike_rate %.4f->%.4f" % (base_row.get("spike_rate", 0.0),
                                                        row_i.get("spike_rate", 0.0)))
        if float(row_i.get("abs_p999_mm", 0.0)) > float(base_row.get("abs_p999_mm", 0.0)) * (1.0 + tol) + 1e-9:
            regress_i.append("abs_p999_mm %.2f->%.2f" % (base_row.get("abs_p999_mm", 0.0),
                                                         row_i.get("abs_p999_mm", 0.0)))
        trials[name] = {
            "changed_vertices": _changed_count(old_w, weights),
            "p999": p_i, "worst_by_class": f_i, "spike_rate": row_i.get("spike_rate", 0.0),
            "abs_p999_mm": row_i.get("abs_p999_mm", 0.0), "verdict": v_i,
            "regressions": regress_i,
        }
        if name != "R0" and p_i < p0 * (1.0 - 5e-4) and not regress_i and v_i == verdict0:
            metric = (p_i, row_i.get("spike_rate", 0.0))
            if best_metric is None or metric < best_metric:
                best_metric = metric
                best_name = name
    _set_weights(ob, old_w)
    ps._flush()
    accepted = False
    sel = None
    held_info = None
    blind_info = None
    if best_name is not None:
        _set_weights(ob, cands[best_name])
        ps._flush()
        rows1 = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=o.refine,
                         refine_mode=o.refine_mode, limits=limits)
        worst1, verdict1 = ps.verdict(rows1, limits)
        held1 = ps.sweep(arm, meshes, [o.bone], held_x, held_z, limits=limits)
        hw1, hv1 = ps.verdict(held1, limits)
        blind1 = ps.sweep(arm, meshes, [o.bone], blind_x, blind_z, limits=limits)
        bw1, bv1 = ps.verdict(blind1, limits)
        f1, hf1, bf1 = _flat_worst(rows1), _flat_worst(held1), _flat_worst(blind1)
        regress = []
        for label, fb, fc in (("optimized", base_f, f1),
                              ("heldout", hf0, hf1), ("blind", bf0, bf1)):
            for c in ("skin", "hair", "cloth"):
                if fc[c] > fb[c] * (1.0 + tol) + 1e-9:
                    regress.append("%s:%s %.3f->%.3f" % (label, c, fb[c], fc[c]))
        p1, hp1, bp1 = _p999(worst1, target), _p999(hw1, target), _p999(bw1, target)
        improved = p1 < p0 * (1.0 - 5e-4)
        accepted = bool(improved and not regress and verdict1 == verdict0)
        sel = {"name": best_name, "p999_before": p0, "p999_after": p1,
               "worst_by_class_before": base_f, "worst_by_class_after": f1,
               "verdict_before": verdict0, "verdict_after": verdict1}
        held_info = {"xs": held_x, "zs": held_z, "before_p999": hp0, "after_p999": hp1,
                     "baseline": hf0, "candidate": hf1,
                     "verdict_before": hv0, "verdict_after": hv1}
        blind_info = {"xs": blind_x, "zs": blind_z, "before_p999": bp0, "after_p999": bp1,
                      "baseline": bf0, "candidate": bf1,
                      "verdict_before": bv0, "verdict_after": bv1}
        if not accepted:
            _set_weights(ob, old_w)
            ps._flush()
    rep = {
        "accepted": accepted, "rolled_back": not accepted,
        "target_class": target, "target_part": part,
        "worst_pose": {"bone": w0.get("bone"), "x": w0.get("x"), "z": w0.get("z")},
        "region_seeds": len(seeds), "region_vertices": len(region),
        "selected": sel, "trials": trials,
        "heldout": held_info, "blind": blind_info,
        "candidate_count": len(cands),
    }
    shots = []
    if o.shotdir and sel:
        os.makedirs(o.shotdir, exist_ok=True)
        wx, wz = w0.get("x"), w0.get("z")
        _set_weights(ob, old_w)
        ps._flush()
        shots += ps.render_tear(arm, meshes, w0["bone"], wx, wz,
                                os.path.join(o.shotdir, "repair_before.png"), limit=limits[target])
        _set_weights(ob, cands[best_name])
        ps._flush()
        shots += ps.render_tear(arm, meshes, w0["bone"], wx, wz,
                                os.path.join(o.shotdir, "repair_after.png"), limit=limits[target])
        _set_weights(ob, old_w)
        ps._flush()
    rep["shots"] = shots
    if accepted and o.out_blend:
        _set_weights(ob, cands[best_name])
        ps._flush()
        bpy.ops.wm.save_as_mainfile(filepath=o.out_blend)
        rep["out_blend"] = o.out_blend
    write_json(o.out_report, rep)
    if sel:
        print("POSE-REPAIR %s candidate=%s region=%d p999 %.3f→%.3f held %.3f→%.3f blind %.3f→%.3f verdict %s→%s"
              % ("ACCEPT" if accepted else "ROLLBACK", sel["name"], len(region),
                 p0, sel["p999_after"], hp0, held_info["after_p999"],
                 bp0, blind_info["after_p999"], verdict0, sel["verdict_after"]))
    else:
        print("POSE-REPAIR ROLLBACK no improving candidate region=%d p999 %.3f" % (len(region), p0))
    return 0 if accepted else 1

if __name__ == "__main__":
    sys.exit(main())
