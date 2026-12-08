# -*- coding: utf-8 -*-
"""param_sweep.py — 单进程内批量扫「空间平滑」参数，按客观读数选最佳档

    blender -b card1_geo_bound_skirt.blend --python param_sweep.py -- \
        --part cloth_top --poses 45,70,90 --grid "0:0,20:2,20:3,30:2,30:3,40:2,40:3,50:2,50:3,60:3,80:3" \
        --json out.json

为什么单进程批量：
  Blender 启动 + 打开 blend 约 2s/次，18 档 × 3 姿势若每次重开要 1 分钟以上；
  同一进程里「重开文件 → 平滑 → 逐个姿势求值」可以把单档压到 3–6s。
  
指标（每个参数档 × 每个角度）：
  p99.9 / max / 尖刺数(>2.5× 且 >10mm) / 尖刺占比 / maxdisp / 权重对比度
过度平滑的守卫：
  - `maxdisp` 相对基线掉 >5% → 说明弯腰时整件跟不动了（把运动吃掉，不是修好）；
  - `contrast`（每顶点 top1−top2 脊柱权重）掉到 <0.15 → 躯干变刚体，弯腰像橡胶管。
"""
from __future__ import annotations

import json, sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import kdtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pose_util

o = {}
a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
for tok in a:
    if tok.startswith("--"):
        k = tok[2:]
        o[k] = True
    else:
        if o and isinstance(list(o.values())[-1], bool):
            # 上一个 key 等值
            key = list(o.keys())[-1]
            o[key] = tok
part = str(o.get("part", "cloth_top"))
poses = [float(x) for x in str(o.get("poses", "45,70,90")).split(",")]
grid = [g for g in str(o.get("grid", "0:0,20:3,40:3")).split(",") if g]
js_out = str(o.get("json", ""))
bones = str(o.get("bones", "auto"))
base_file = bpy.data.filepath

SPINE = ("DEF-spine", "DEF-breast", "DEF-pelvis")


def part_obj():
    for ob in bpy.data.objects:
        if ob.type == "MESH" and (ob.name == part or ob.name.startswith(part + "_")):
            return ob
    return None


def weights(ob, names):
    idx = {g.name: g.index for g in ob.vertex_groups}
    n = len(ob.data.vertices)
    w = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in w.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    return w


def wstats(ob, names, edges=None):
    w = weights(ob, names)
    W = np.stack([w[nm] for nm in w], 1)
    s = W.sum(1, keepdims=True)
    W = np.divide(W, s, out=np.zeros_like(W), where=s > 1e-6)
    srt = np.sort(W, 1)[:, ::-1]
    top1 = float(np.mean(W.max(1))) if W.size else 0.0
    contrast = float(np.median(srt[:, 0] - srt[:, 1])) if W.shape[1] > 1 else 1.0
    if edges is None:
        edges = [(e.vertices[0], e.vertices[1]) for e in ob.data.edges]
    grad = max((max(abs(W[a, k] - W[b, k]) for k in range(W.shape[1])) for a, b in edges), default=0.0)
    return top1, contrast, float(grad)


def smooth(ob, names, radius, iters):
    n = len(ob.data.vertices)
    co = [ob.matrix_world @ v.co for v in ob.data.vertices]
    kd = kdtree.KDTree(n)
    for i, c in enumerate(co):
        kd.insert(c, i)
    kd.balance()
    nb = [[i for (_, i, _) in kd.find_range(co[i], radius)] for i in range(n)]
    w = weights(ob, names)
    for _ in range(iters):
        for nm in w:
            arr = w[nm]
            w[nm] = np.array([arr[nb[i]].mean() if nb[i] else arr[i] for i in range(n)])
    for nm, arr in w.items():
        g = ob.vertex_groups[nm]
        for i in range(n):
            if arr[i] > 1e-5:
                g.add([i], float(arr[i]), "REPLACE")
            else:
                g.remove([i])
    wset = set(names)
    for v in ob.data.vertices:
        s = sum(gr.weight for gr in v.groups if ob.vertex_groups[gr.group].name in wset)
        if s > 1e-6 and abs(s - 1.0) > 1e-6:
            for gr in v.groups:
                if ob.vertex_groups[gr.group].name in wset:
                    gr.weight /= s
                    ob.vertex_groups[gr.group].add([v.index], gr.weight, "REPLACE")
    top1, contrast, grad = wstats(ob, names)
    return top1, contrast, grad


def anchor_points(names):
    """锚点：与布件在 rest 上贴着的身体件（肩/颈），用来判「布有没有跟着身体走」"""
    pts, who = [], []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.name not in names:
            continue
        for v in ob.data.vertices:
            pts.append(ob.matrix_world @ v.co)
            who.append(ob.name)
    return pts, who


def seam_samples(ob, pts, names, tol):
    kd = kdtree.KDTree(len(pts))
    for i, c in enumerate(pts):
        kd.insert(c, i)
    kd.balance()
    idx = []
    for v in ob.data.vertices:
        c = ob.matrix_world @ v.co
        hit = kd.find_range(c, tol)
        if hit:
            idx.append((v.index, min(hit, key=lambda h: h[2])[1]))
    return idx


def eval_pos(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    P = np.array([v.co[:] for v in me.vertices])
    ev.to_mesh_clear()
    return P


def measure(ob, rest, edges, l0ok, arm, bone, deg, seam=None):
    """seam=(cloth_idx, anchor_idx, anchor_rest, anchor_cur)"""
    pb = arm.pose.bones[bone]
    pose_util.mute(pb)
    pose_util.set_world(pb, "x", deg)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    P = np.array([v.co[:] for v in me.vertices])
    ev.to_mesh_clear()
    e = edges[l0ok]
    l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
    l1 = np.linalg.norm(P[e[:, 0]] - P[e[:, 1]], axis=1)
    ratio = l1 / l0
    grow = (l1 - l0) * 1000.0
    disp = np.linalg.norm(P - rest, axis=1).max() * 1000.0
    spikes = int(((ratio > 2.5) & (grow > 10)).sum())
    seam_err = None
    if seam is not None:
        s_idx, s_anchor, s_rest_anchor, cur = seam
        d_cloth = P[s_idx] - rest[s_idx]
        d_anchor = cur[s_anchor] - s_rest_anchor[s_anchor]
        err = np.linalg.norm(d_cloth - d_anchor, axis=1) * 1000.0
        seam_err = dict(n=int(len(err)), p95=round(float(np.percentile(err, 95)), 1),
                        mean=round(float(err.mean()), 1))
    return dict(p999=float(np.percentile(ratio, 99.9)), max=float(ratio.max()),
                spikes=spikes, spike_rate=round(spikes / max(len(ratio), 1), 5),
                maxdisp=round(float(disp), 1), edges=int(len(ratio)), seam=seam_err)


ANCHOR_NAMES = [x for x in str(o.get("anchor", "arm_L,arm_R,head")).split(",") if x]
anchor_objs, anchor_rest = [], np.zeros((0, 3))


def build_anchors():
    """每次重开文件后必须重建：PointerRNA 会随 open_mainfile 失效"""
    global anchor_objs, anchor_rest
    anchor_objs, rest = [], []
    for nm in ANCHOR_NAMES:
        ob = bpy.data.objects.get(nm)
        if ob is None or ob.type != "MESH":
            continue
        anchor_objs.append(ob)
        for v in ob.data.vertices:
            rest.append((ob.matrix_world @ v.co)[:])
    anchor_rest = np.array(rest, dtype=float) if rest else np.zeros((0, 3))


def anchor_cur():
    out = []
    for ob in anchor_objs:
        out.append(eval_pos(ob))
    return np.vstack(out)


def make_seam(ob, tol=0.006):
    pts = anchor_rest
    kd = kdtree.KDTree(len(pts))
    for i_, c in enumerate(pts):
        kd.insert(c, i_)
    kd.balance()
    ci, ai = [], []
    for v in ob.data.vertices:
        c = (ob.matrix_world @ v.co)[:]
        hit = kd.find_range(c, tol)
        if hit:
            ci.append(v.index)
            ai.append(min(hit, key=lambda h: h[2])[1])
    return np.array(ci), np.array(ai)


rows = []
for cfg in grid:
    rad_mm, it = cfg.split(":")
    radius = float(rad_mm) / 1000.0
    iters = int(it)
    bpy.ops.wm.open_mainfile(filepath=base_file)
    ob = part_obj()
    build_anchors()
    if ob is None:
        print("SWEEP no-part", part); break
    names = ([g.name for g in ob.vertex_groups if g.name.startswith(SPINE)]
             if bones == "auto" else [b.strip() for b in bones.split(",") if b.strip()])
    names = [nm for nm in names if nm in ob.vertex_groups]
    rest = np.array([v.co[:] for v in ob.data.vertices])
    edges = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges])
    l0all = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1) * 1000.0
    med = float(np.median(l0all))
    l0ok = l0all >= max(0.5, 0.02 * med)
    seam = make_seam(ob) if anchor_objs else None
    if radius > 0:
        top1, contrast0, grad0 = smooth(ob, names, radius, iters)
        label = f"r{rad_mm}x{it}"
    else:
        top1, contrast0, grad0 = wstats(ob, names, [(e.vertices[0], e.vertices[1]) for e in ob.data.edges])
        label = "base"
    arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a_: len(a_.data.bones))
    r = dict(cfg=cfg, label=label, radius_mm=float(rad_mm), iters=iters,
             groups=len(names), contrast=round(contrast0, 3), top1=round(top1, 3),
             grad_in=round(grad0, 3))
    for deg in poses:
        add_seam = (seam[0].size > 0)
        pose_util.unmute_all()
        pb = arm.pose.bones["DEF-spine.003"]
        pose_util.mute(pb)
        pose_util.set_world(pb, "x", deg)
        bpy.context.view_layer.update()
        cur = anchor_cur() if add_seam else None
        r[f"p{int(deg)}"] = measure(ob, rest, edges, l0ok, arm, "DEF-spine.003", deg,
                                    seam=(seam[0], seam[1], anchor_rest, cur) if add_seam else None)
    pose_util.unmute_all()
    print("SWEEP", label, json.dumps({k: v for k, v in r.items() if k.startswith("p")}, ensure_ascii=False))
    rows.append(r)

if js_out:
    Path(js_out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SWEEP written", js_out)
