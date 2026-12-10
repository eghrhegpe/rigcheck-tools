# -*- coding: utf-8 -*-
"""weight_cross.py — 指骨串权重探针：数、改、验三件事一起出（默认只读）

    blender -b x.blend -P _rigcheck/weight_cross.py -- [--part arm_R] [--side R] \
        [--margin 0.003] [--apply] [--save x.fixed.blend] [--json r.json]

判据（几何，不看统计）：每个顶点取其家族内主导骨；若「最近指骨」不是它、且
距离优势 > margin（默认 3mm），记为串。**同链相邻节**（f6.03 输给 f6.02 这类）单独计数，
属分带重叠的正常项，不进判红。

为什么不能靠统计（ADR-009 §二十.90）：Tripo 权重已归一，串指是「方向错」不是「量错」，
有权率/权重和/影响骨数/purity 在缺陷点与正常点上读数一致 —— 统计工具在这里天然失明。
姿态也大半失明（弯指 40° 位移变化 p50 = 0.00mm），真正看得见的是几何判据与跨边台阶。

处置（--apply）：把串出去的那部分权重按 `--frac`（默认 0.5）搬给最近指骨，再对受影响
顶点做一轮一环平滑并逐点归一；`--save` 另存副本，原文件不动。
"""
import json
import math
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def is_finger(name, side="R"):
    """`DEF-f3.02.R` / `DEF-thumb.01.R` 是真指骨；`DEF-forearm.R` 不算。"""
    if not name.endswith("." + side):
        return False
    stem = name.split(".")[0]
    if stem == "DEF-thumb":
        return True
    return stem.startswith("DEF-f") and stem[5:6].isdigit()


def same_chain(a, b):
    """同一条指链（只差一节号）→ 分带重叠，不算串。"""
    return a.split(".")[0] == b.split(".")[0]


def classify(dom, near, d_own, d_near, margin=0.003):
    """ok / same（同链邻节）/ cross（跨链抢权重）/ none（无主导骨）。"""
    if dom is None or near is None:
        return "none"
    if dom == near:
        return "ok"
    if same_chain(dom, near):
        return "same"
    return "cross" if (d_own - d_near) > margin else "ok"


def verdict(n_cross, step_p95=None, step_p95_max=0.65):
    """跨链串点 0 且台阶 p95 不超线 → PASS；有串点 → FAIL。"""
    if n_cross <= 0 and (step_p95 is None or step_p95 <= step_p95_max):
        return "PASS"
    return "FAIL"


def _co(m):
    import pose_sweep as ps
    return ps._co(m).astype(float)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    import bone_views as bv

    part = str(o.get("part", ""))
    side = str(o.get("side", "R"))
    margin = float(o.get("margin", 0.003))
    frac = float(o.get("frac", 0.5))
    smooth = int(o.get("smooth-rings", 1))
    if not part:
        import finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    if m is None:
        print("WEIGHT_CROSS SKIP 没有件 " + part)
        return 2
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if arm is None:
        print("WEIGHT_CROSS SKIP 没有手骨")
        return 2

    fam = [b for b in arm.data.bones if b.name.endswith("." + side)
           and (is_finger(b.name, side) or b.name == "DEF-hand." + side)]
    fingers = [b.name for b in fam if is_finger(b.name, side)]
    if not fingers:
        print("WEIGHT_CROSS SKIP 家族内没有指骨")
        return 2
    gname = {m.vertex_groups[b.name].index: b.name for b in fam if b.name in m.vertex_groups}
    seg = {b.name: (np.array(b.head_local, float), np.array(b.tail_local, float)) for b in fam}
    V = _co(m)
    dmat = np.stack([bv.dist_to_seg(V, *seg[f]) for f in fingers], axis=1)
    near_i = np.argmin(dmat, axis=1)

    def w_of(i):
        return {gname[g.group]: g.weight for g in m.data.vertices[i].groups if g.group in gname}

    dom = {}
    for i in range(len(m.data.vertices)):
        w = w_of(i)
        dom[i] = max(w, key=w.get) if w else None

    rows = {"ok": [], "same": [], "cross": [], "none": [], "palm": []}
    for i, bn in dom.items():
        ni = int(near_i[i])
        if bn == "DEF-hand." + side:          # 掌区归手骨是正常的，不算串指
            rows["palm"].append((i, bn, ni))
            continue
        kind = classify(bn, fingers[ni], dmat[i, fingers.index(bn)] if bn in fingers else 9.9,
                        dmat[i, ni], margin)
        rows[kind].append((i, bn, ni))
    cross = rows["cross"]

    def step_p95():
        """跨边同名骨权重差 = 折叠风险代理（系数越平滑越小）。"""
        vals = [w_of(i) for i in range(len(m.data.vertices))]
        per = []
        for e in m.data.edges:
            a, b = vals[e.vertices[0]], vals[e.vertices[1]]
            d = [abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in (set(a) | set(b))]
            per.append(max(d) if d else 0.0)
        return float(np.percentile(per, 95)), float(np.percentile(per, 99))

    step0 = step_p95()
    idx = [r[0] for r in cross]

    def pose_shift():
        """逐指末端弯 40°，量受影响点相对静止位的位移（mm）。"""
        out = {}
        if not idx:
            return out
        for bn in [f for f in fingers if f.endswith(".03." + side)]:
            for b in arm.pose.bones:
                b.rotation_mode = "XYZ"
                b.rotation_euler = (0, 0, 0)
            pb = arm.pose.bones.get(bn)
            if pb is None:
                continue
            pb.rotation_euler = (0, math.radians(40), 0)
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            me = m.evaluated_get(dg).to_mesh()
            P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
            m.evaluated_get(dg).to_mesh_clear()
            out[bn] = np.linalg.norm(P - V, axis=1)[idx]
            pb.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
        return out

    p0 = pose_shift()
    res = {"part": part, "side": side, "margin_mm": margin * 1000.0,
           "n_cross": len(cross), "n_same_chain": len(rows["same"]),
           "n_ok": len(rows["ok"]), "n_no_dom": len(rows["none"]),
           "n_palm": len(rows["palm"]),
           "pairs": sorted({"%s->%s" % (r[1], fingers[r[2]]) for r in cross}),
           "step_p95_before": round(step0[0], 4), "step_p99_before": round(step0[1], 4),
           "pose_before_mm": {k: round(float(np.median(v)), 2) for k, v in p0.items()},
           "verdict_before": verdict(len(cross), step0[0])}

    if o.get("apply") and cross:
        moved = []
        for i, bn, ni in cross:
            wv = w_of(i).get(bn, 0.0)
            m.vertex_groups[bn].add([i], wv * (1.0 - frac), "REPLACE")
            m.vertex_groups[fingers[ni]].add([i], wv * frac, "ADD")
            moved.append(wv * frac)
        # 一环平滑：只在受影响点+1 环上做一次，逐点按家族权重和归一
        nb = {}
        for e in m.data.edges:
            a, b = e.vertices
            nb.setdefault(a, set()).add(b)
            nb.setdefault(b, set()).add(a)
        ring = set(idx)
        for r in range(smooth):
            nxt = set(ring)
            for i in ring:
                nxt |= nb.get(i, set())
            ring = nxt
        for i in ring:
            base = w_of(i)
            acc = {k: v for k, v in base.items()}
            n = 1
            for j in nb.get(i, set()):
                for k, v in w_of(j).items():
                    acc[k] = acc.get(k, 0.0) + v
                n += 1
            tot = sum(acc.values())
            if tot <= 1e-6:
                continue
            for k, v in acc.items():
                if k in m.vertex_groups:
                    m.vertex_groups[k].add([i], v / tot, "REPLACE")
        res["moved_weight"] = round(float(sum(moved)), 3)
        res["moved_p50"] = round(float(np.median(moved)), 3) if moved else 0.0
        res["frac"] = frac
        res["smooth_rings"] = smooth
        # 复核
        dmat2 = np.stack([bv.dist_to_seg(_co(m), *seg[f]) for f in fingers], axis=1)
        near2 = np.argmin(dmat2, axis=1)
        dom2 = {}
        for i in range(len(m.data.vertices)):
            w = w_of(i)
            dom2[i] = max(w, key=w.get) if w else None
        left = 0
        for i, bn in dom2.items():
            if bn is None or bn not in fingers:
                continue
            ni = int(near2[i])
            if classify(bn, fingers[ni], dmat2[i, fingers.index(bn)], dmat2[i, ni], margin) == "cross":
                left += 1
        step1 = step_p95()
        p1 = pose_shift()
        res["n_cross_after"] = left
        res["step_p95_after"] = round(step1[0], 4)
        res["pose_after_mm"] = {k: round(float(np.median(v)), 2) for k, v in p1.items()}
        res["pose_shift_mm"] = {k: round(float(np.median(np.abs(p1[k] - p0[k]))), 2)
                                for k in p1 if k in p0}
        res["verdict_after"] = verdict(left, step1[0])
        sp = str(o.get("save", ""))
        if sp:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(sp))
            res["saved"] = os.path.abspath(sp)

    print("WEIGHT_CROSS %s｜跨链串 %d 点／同链邻节 %d 点｜台阶 p95 %.3f→%s｜%s%s" % (
        part, res["n_cross"], res["n_same_chain"], res["step_p95_before"],
        res.get("step_p95_after", "-"), res["verdict_after"] if o.get("apply") else res["verdict_before"],
        ("｜" + json.dumps(res["pairs"], ensure_ascii=False)) if res["pairs"] else ""))
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("WEIGHT_CROSS json -> " + jp)
    return 0 if (res.get("verdict_after") or res["verdict_before"]) == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main() or 0)
