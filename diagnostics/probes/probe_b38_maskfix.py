"""批38：手腿互斥掩码重绑 A/B——BLEED 清不清得掉，清完之后动起来撕不撕。

做法（单件、只改权重，不动拓扑/骨架）：
1. classify() 找 BLEED 顶点，按"最近骨所属肢体族"定该顶点的应属区域（arm/leg/axis）。
2. 掩码：与区域族冲突的顶点组权重一律清零，质量按原比例重分给同族里最近的骨。
3. 归一化后重跑 classify：BLEED 应归零。
4. 形变体检：thigh 前抬 45° + forearm 屈 45°，量受影响顶点的位移与边长伸长（修复前 vs 修复后）。

用法：blender -b --factory-startup -P probe_b38_maskfix.py -- <glb> [--json out] [--deg 45]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

from core.geom import seg_dist
from core.owner import chain_family as _cf, classify
from core.side import (center_bones, geo_side_2d, hip_halfwidth, side_axis,
                       side_of_english, side_of_name)


def frame(arm):
    B = {b.name: b for b in arm.data.bones}
    eng = len({side_of_name(n) for n in B if side_of_name(n)}) < 2
    heads = {n: (b.head_local.x * 1000, b.head_local.y * 1000) for n, b in B.items()}
    axis, mid, _ = side_axis(heads, eng)
    hw = hip_halfwidth(heads, axis, mid, eng)
    eps = 0.30 * hw if hw else 5.0
    segs = {n: (np.array([b.head_local.x, b.head_local.y, b.head_local.z]) * 1000,
                np.array([b.tail_local.x, b.tail_local.y, b.tail_local.z]) * 1000)
            for n, b in B.items() if n.startswith("DEF-")}
    parent_of = {n: (b.parent.name if b.parent else None) for n, b in B.items()}
    sf = (lambda n: side_of_english(n)) if eng else (lambda n: side_of_name(n))
    return B, eng, axis, mid, eps, segs, parent_of, sf


def eval_verts(ob, dg):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    out = np.array([[v.co.x, v.co.y, v.co.z] for v in me.vertices]) * 1000.0
    ev.to_mesh_clear()
    return out


def pose_and_rest(arm, deg):
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0, 0, 0)
    hits = {}
    for pb in arm.pose.bones:
        low = pb.name.lower()
        if any(k in low for k in ("thigh", "upleg", "upperleg", "femur")):
            pb.rotation_euler = (np.radians(deg), 0, 0)      # 前抬
            hits["thigh"] = pb.name
        elif any(k in low for k in ("forearm", "lowerarm")):
            pb.rotation_euler = (0, 0, np.radians(deg))      # 内屈
            hits["forearm"] = pb.name
    bpy.context.view_layer.update()
    return hits


SMOOTH = 3
RINGS = 3


def run(path, deg=45):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda o: len(o.data.bones))
    B, eng, axis, mid, eps, segs, parent_of, sf = frame(arm)
    objs = [o for o in bpy.data.objects if o.type == "MESH"
            and any(m.type == "ARMATURE" for m in o.modifiers)]
    rec = {"asset": os.path.basename(path), "meshes": len(objs)}

    dg = bpy.context.evaluated_depsgraph_get()
    rest = {o.name: eval_verts(o, dg) for o in objs}

    # ---- 修复前：BLEED + 形变 ----
    before = {}
    bleed_mask = {}
    for ob in objs:
        names = [g.name for g in ob.vertex_groups]
        if not names:
            continue
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x, (mw @ v.co).y, (mw @ v.co).z] for v in ob.data.vertices]) * 1000.0
        geo = geo_side_2d(pts[:, :2], mid, axis, eps)
        r = classify(pts, W, names, segs, sf, geo, parent_of=parent_of)
        before[ob.name] = r
        bleed_mask[ob.name] = r["_bleed"]
    pose_and_rest(arm, 0)
    dg = bpy.context.evaluated_depsgraph_get()
    base = {o.name: eval_verts(o, dg) for o in objs}
    hits = pose_and_rest(arm, deg)
    dg = bpy.context.evaluated_depsgraph_get()
    posed0 = {o.name: eval_verts(o, dg) for o in objs}
    disp_before = {n: np.linalg.norm(posed0[n] - base[n], axis=1) for n in posed0}

    # ---- 掩码修复 ----
    fixed = {}
    for ob in objs:
        names = [g.name for g in ob.vertex_groups]
        if not names or not bleed_mask[ob.name].any():
            continue
        idx = np.where(bleed_mask[ob.name])[0]
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x, (mw @ v.co).y, (mw @ v.co).z] for v in ob.data.vertices]) * 1000.0
        r = before[ob.name]
        # 顶点应属区域 = 最近骨的族（用 classify 的内部距离表反推）
        near = r["_near_name"]
        fam = np.array([_cf(x, parent_of)
                        for x in near], dtype=object)
        col = {n: j for j, n in enumerate(names)}
        cand_names = [n for n in names if n in segs]
        for i in idx:
            vi = ob.data.vertices[i]
            target_fam = fam[i] if fam[i] != "axis" else None
            keep, move = {}, 0.0
            for g in vi.groups:
                gn = names[g.group]
                gf = _cf(gn, parent_of)
                if target_fam and gf == target_fam:
                    keep[gn] = g.weight
                elif target_fam and gf != "axis":
                    move += g.weight      # 冲突族：没收
                else:
                    keep[gn] = g.weight
            if move <= 0:
                continue
            # 分给同族里离该顶点最近的骨
            best, bd = None, np.inf
            for cn in cand_names:
                cf = _cf(cn, parent_of)
                if target_fam and cf != target_fam:
                    continue
                d = float(seg_dist(pts[i], segs[cn][0], segs[cn][1]))
                if d < bd:
                    best, bd = cn, d
            if best is None:
                continue
            keep[best] = keep.get(best, 0.0) + move
            tot = sum(keep.values()) or 1.0
            for gn, w in keep.items():
                ob.vertex_groups[gn].add([int(i)], float(w / tot), "REPLACE")
        # ---- 羽化：BLEED 集扩 3 圈 + 邻域权重平滑，避免硬掩码在边界上撕 ----
        if SMOOTH > 0:
            n = len(ob.data.vertices)
            adj = [[] for _ in range(n)]
            for e in ob.data.edges:
                a, b2 = int(e.vertices[0]), int(e.vertices[1])
                adj[a].append(b2)
                adj[b2].append(a)
            region = np.zeros(n, dtype=bool)
            region[idx] = True
            front = region.copy()
            for _ in range(RINGS):
                nxt = front.copy()
                for vi in np.where(front)[0]:
                    for nb in adj[vi]:
                        nxt[nb] = True
                front = nxt
            region = front
            W2 = np.zeros((n, len(names)))
            for i, v in enumerate(ob.data.vertices):
                for g in v.groups:
                    W2[i, g.group] = g.weight
            for _ in range(SMOOTH):
                Wn = W2.copy()
                for vi in np.where(region)[0]:
                    if not adj[vi]:
                        continue
                    m = W2[adj[vi]].mean(axis=0)
                    Wn[vi] = 0.5 * W2[vi] + 0.5 * m
                W2 = Wn
            W2[region] = np.clip(W2[region], 0.0, None)
            tot = W2[region].sum(axis=1, keepdims=True)
            tot[tot <= 0] = 1.0
            W2[region] = W2[region] / tot
            for gi, gn in enumerate(names):
                vg = ob.vertex_groups[gn]
                for vi in np.where(region)[0]:
                    w = float(W2[vi, gi])
                    if w > 1e-4:
                        vg.add([int(vi)], w, "REPLACE")
                    else:
                        vg.remove([int(vi)])
            rec_region = int(region.sum())
        else:
            rec_region = int(idx.size)
        fixed[ob.name] = rec_region

    # ---- 边长伸长：受影响顶点的邻边，形变前后长度比 ----
    def stretch(pre, post, ob, mask):
        if not mask[ob.name].any():
            return None
        E = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges])
        if not len(E):
            return None
        m = mask[ob.name]
        sel = E[m[E[:, 0]] | m[E[:, 1]]]
        if not len(sel):
            return None
        l0 = np.linalg.norm(pre[ob.name][sel[:, 0]] - pre[ob.name][sel[:, 1]], axis=1)
        l1 = np.linalg.norm(post[ob.name][sel[:, 0]] - post[ob.name][sel[:, 1]], axis=1)
        ok = l0 > 0.05
        if not ok.any():
            return None
        ratio = l1[ok] / l0[ok]
        return {"edges": int(ok.sum()), "p50": round(float(np.percentile(ratio, 50)), 3),
                "p99": round(float(np.percentile(ratio, 99)), 3),
                "max": round(float(ratio.max()), 3)}

    stretch_before = {n: stretch(base, posed0, o, bleed_mask) for n, o in
                      [(o.name, o) for o in objs]}
    rec_stretch_before = stretch_before

    # ---- 修复后读数 ----
    after_cnt = {"bleed": 0, "ok": 0, "side": 0, "undecided": 0}
    for ob in objs:
        names = [g.name for g in ob.vertex_groups]
        if not names:
            continue
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x, (mw @ v.co).y, (mw @ v.co).z] for v in ob.data.vertices]) * 1000.0
        geo = geo_side_2d(pts[:, :2], mid, axis, eps)
        r = classify(pts, W, names, segs, sf, geo, parent_of=parent_of)
        for k in after_cnt:
            after_cnt[k] += r[k]
    dg = bpy.context.evaluated_depsgraph_get()
    base2 = {o.name: eval_verts(o, dg) for o in objs}
    pose_and_rest(arm, 0)
    dg = bpy.context.evaluated_depsgraph_get()
    base2 = {o.name: eval_verts(o, dg) for o in objs}
    pose_and_rest(arm, deg)
    dg = bpy.context.evaluated_depsgraph_get()
    posed1 = {o.name: eval_verts(o, dg) for o in objs}
    disp_after = {n: np.linalg.norm(posed1[n] - base2[n], axis=1) for n in posed1}

    def stat(d, mask, ob):
        m = mask[ob]
        if not m.any():
            return None
        return [round(float(np.median(d[ob][m])), 2), round(float(d[ob][m].max()), 2)]

    rec["pose_hits"] = hits
    rec["deg"] = deg
    rec["bleed_before"] = {n: int(before[n]["bleed"]) for n in before}
    rec["bleed_after"] = after_cnt["bleed"]
    rec["ok_after"] = after_cnt["ok"]
    rec["side_after"] = after_cnt["side"]
    rec["fixed_verts"] = fixed
    rec["smooth"], rec["rings"] = SMOOTH, RINGS
    rec["disp_before"] = {n: stat(disp_before, bleed_mask, n) for n in disp_before}
    rec["disp_after_all"] = {n: [round(float(np.median(disp_after[n])), 2),
                                 round(float(disp_after[n].max()), 2)] for n in disp_after}
    # 受影响顶点（原 BLEED 集）修复后的位移
    rec["disp_after"] = {n: stat(disp_after, bleed_mask, n) for n in disp_after}
    st_after = {}
    for o in objs:
        st_after[o.name] = stretch(base2, posed1, o, bleed_mask)
    rec["stretch_before"] = rec_stretch_before
    rec["stretch_after"] = st_after
    return rec


def main(argv):
    a = list(argv)
    paths, out, deg = [], None, 45
    while a:
        t = a.pop(0)
        if t == "--json":
            out = a.pop(0)
        elif t == "--deg":
            deg = float(a.pop(0))
        elif t == "--smooth":
            global SMOOTH
            SMOOTH = int(a.pop(0))
        elif t == "--rings":
            global RINGS
            RINGS = int(a.pop(0))
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    res = []
    for p in paths:
        if not os.path.isabs(p) and not os.path.exists(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        try:
            res.append(run(p, deg))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:200]})
    if out:
        write_json(out, res, indent=1)
    for r in res:
        print("MASKFIX " + json.dumps(r, ensure_ascii=False)[:900])


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
