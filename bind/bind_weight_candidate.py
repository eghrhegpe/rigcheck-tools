# -*- coding: utf-8 -*-
"""bind_weight_candidate.py — 实验 B：在真实资产上生成 W0–W4 局部权重修复候选。

    blender -b --factory-startup <asset.blend> -P bind/bind_weight_candidate.py -- \
        --candidate W3 --clusters /tmp/clip_walk_strain.json \
        --mesh cloth_skirt_material --out /tmp/w3.blend --report /tmp/w3.json

候选（全部从同一原始资产独立生成，不链式污染；只修改 repair_region 内顶点）：
  W0 原始权重（只落盘/记录）
  W1 局部平滑（region 内拉普拉斯平滑，边界外固定）
  W2 高置信度权重迁移（region 内最近身体表面距离 <= max_dist 的顶点直接迁移）
  W3 高置信度锚点 + 拓扑调和补全（低置信度区域补全，边界外固定）
  W4 骨族约束（只允许 hips/spine/thigh）+ 左右侧归属约束 + 补全

注意：Weight Inpainting 不会凭空创造裙骨；本脚本只改权重，不改骨架/拓扑/动作。
"""
import argparse
import json
import os
import sys

import bpy

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from paths_hash import chunks_digest  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402
from bind.bind_weight_repair import (apply_local_weights, filter_bones,  # noqa: E402
                                     smooth_local_weights, anchor_and_inpaint)

ALLOWED_SKIRT_FAMILY = ["DEF-hips", "DEF-spine", "DEF-thigh.L", "DEF-thigh.R"]


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True, choices=["W0", "W1", "W2", "W3", "W4"])
    ap.add_argument("--clusters", default="", help="anim_clip_suite 输出 JSON（clusters 区域模式必填）")
    ap.add_argument("--mesh", default="cloth_skirt_material")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--top-clusters", type=int, default=3)
    ap.add_argument("--max-dist", type=float, default=0.03, help="高置信度迁移距离上限(m)")
    ap.add_argument("--smooth-iters", type=int, default=4)
    ap.add_argument("--smooth-factor", type=float, default=0.5)
    ap.add_argument("--inpaint-iters", type=int, default=150)
    ap.add_argument("--side-threshold", type=float, default=0.03)
    ap.add_argument("--protect-boundary", action="store_true")
    ap.add_argument("--side-constraint", action="store_true", help="修复区内按左右侧禁对侧大腿权重")
    ap.add_argument("--clip", default="walk")
    ap.add_argument("--region-mode", choices=["clusters", "lower-body"], default="clusters",
                    help="修复区选择：clusters=既有应变聚类；lower-body=静息世界坐标 z<=--smooth-zmax 的全身下半区")
    ap.add_argument("--smooth-zmax", type=float, default=0.65,
                    help="lower-body 区域模式的静息高度上限（米）")
    return ap.parse_args(_argv())


def _mesh_weights(ob):
    gi = {g.index: g.name for g in ob.vertex_groups}
    out = []
    for v in ob.data.vertices:
        acc = {}
        for g in v.groups:
            if g.weight > 1e-6:
                acc[gi[g.group]] = float(g.weight)
        # 原始权重保持原样（不主动重归一，方便报告真实修改量）
        out.append(acc)
    return out


def _set_mesh_weights(ob, weights):
    """整件重写顶点组权重；权重非负/归一化由调用方保证。"""
    nv = len(ob.data.vertices)
    existing = {g.name: g for g in ob.vertex_groups}
    all_bones = sorted({bn for w in weights for bn, val in w.items() if val > 1e-8})
    for bn in all_bones:
        if bn not in existing:
            existing[bn] = ob.vertex_groups.new(name=bn)
    all_idx = list(range(nv))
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


def _fingerprint(weights):
    return chunks_digest(("%d:%s:%.8f;" % (i, bn, float(w[bn]))).encode()
                         for i, w in enumerate(weights) for bn in sorted(w))


def _region_from_clusters(path, clip, mesh, top_n):
    d = read_json(path)
    clips = d.get("clips", d)
    c = clips[clip]
    st = c.get("strain") or {}
    cls = [x for x in (st.get("clusters") or []) if x.get("mesh_id") == mesh]
    cls = cls[:max(0, int(top_n))]
    region = sorted({int(v) for x in cls for v in (x.get("repair_region") or [])})
    return region, cls


def _body_kdtree(ob, target_names):
    from mathutils import kdtree
    pts, ws = [], []
    for name in sorted(target_names):
        obb = bpy.data.objects.get(name)
        if obb is None or obb.type != "MESH" or obb == ob:
            continue
        w = _mesh_weights(obb)
        for i, v in enumerate(obb.data.vertices):
            pts.append(tuple(obb.matrix_world @ v.co))
            ws.append(w[i])
    kd = kdtree.KDTree(len(pts))
    for i, co in enumerate(pts):
        kd.insert(co, i)
    kd.balance()
    return kd, ws


def _side_filter(w, x, threshold):
    """左半(x>+thr)禁右大腿，右半(x<-thr)禁左大腿；中线附近保留双侧。"""
    out = dict(w)
    if x > float(threshold):
        out.pop("DEF-thigh.R", None)
    elif x < -float(threshold):
        out.pop("DEF-thigh.L", None)
    return out


def main():
    a = _parse()
    ob = bpy.data.objects.get(a.mesh)
    if ob is None or ob.type != "MESH":
        print("target mesh not found: %s" % a.mesh, file=sys.stderr)
        raise SystemExit(2)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        print("no armature in file", file=sys.stderr)
        raise SystemExit(2)
    # 确保读取的是静息权重（权重不受 pose 影响，但记录矩阵用于坐标）
    nv = len(ob.data.vertices)
    original = _mesh_weights(ob)
    neighbors = _neighbors(ob)
    if a.region_mode == "lower-body":
        region = sorted(i for i, v in enumerate(ob.data.vertices)
                        if float((ob.matrix_world @ v.co).z) <= float(a.smooth_zmax))
        used_clusters = []
    else:
        if not a.clusters:
            print("--clusters is required when --region-mode clusters", file=sys.stderr)
            raise SystemExit(2)
        region, used_clusters = _region_from_clusters(a.clusters, a.clip, a.mesh, a.top_clusters)
    region_set = set(region)
    new = [dict(w) for w in original]
    meta = {"candidate": a.candidate, "mesh": a.mesh, "region_vertices": len(region),
            "region_from_clusters": len(used_clusters), "anchors": 0,
            "transfer_source_meshes": [], "inpaint_iters": a.inpaint_iters,
            "smooth_iters": a.smooth_iters, "max_dist_m": a.max_dist,
            "region_mode": a.region_mode, "smooth_zmax": a.smooth_zmax}

    kd = None
    body_ws = None
    anchors = {}
    if a.candidate in ("W2", "W3", "W4"):
        body_names = [o.name for o in bpy.data.objects if o.type == "MESH" and o != ob]
        kd, body_ws = _body_kdtree(ob, body_names)
        meta["transfer_source_meshes"] = sorted(body_names)
        for vi in region:
            co = ob.matrix_world @ ob.data.vertices[vi].co
            _co, idx, dist = kd.find(co)
            if idx is None or dist > float(a.max_dist):
                continue
            w = body_ws[idx]
            if a.candidate == "W4":
                w = _side_filter(w, float(co.x), a.side_threshold)
                w = filter_bones(w, ALLOWED_SKIRT_FAMILY)
            else:
                w = filter_bones(w)
            if w:
                anchors[int(vi)] = w
        meta["anchors"] = len(anchors)

    if a.candidate == "W1":
        new = smooth_local_weights(original, neighbors, region, iterations=a.smooth_iters,
                                   factor=a.smooth_factor, protect_boundary=a.protect_boundary)
    elif a.candidate == "W2":
        new = apply_local_weights(original, sorted(anchors), [anchors.get(i, original[i])
                                                              for i in range(nv)])
    elif a.candidate in ("W3", "W4"):
        new, _trusted = anchor_and_inpaint(original, neighbors, region, anchors,
                                           iterations=a.inpaint_iters)
    if a.side_constraint and a.candidate != "W0":
        for i in region:
            co = ob.matrix_world @ ob.data.vertices[i].co
            new[i] = filter_bones(_side_filter(new[i], float(co.x), a.side_threshold),
                                  ALLOWED_SKIRT_FAMILY)
    # W0 原样；统一安全检查 + 仅 region 可改
    changed_vertices = 0
    outside_changed = 0
    max_delta = 0.0
    for i in range(nv):
        a_w = original[i] or {}
        b_w = new[i] or {}
        # 原始权重逐字比较（不预先归一化，避免把 1e-8 舍入误计为修改）
        keys = set(a_w) | set(b_w)
        delta = max((abs(a_w.get(k, 0.0) - b_w.get(k, 0.0)) for k in keys), default=0.0)
        if delta > 1e-9:
            changed_vertices += 1
            if i not in region_set:
                outside_changed += 1
            max_delta = max(max_delta, delta)
        if i not in region_set and a.candidate != "W0":
            new[i] = dict(original[i])       # 强制非目标区域逐字保留
        if new[i]:
            if any(v < -1e-9 for v in new[i].values()):
                print("negative weight at vertex %d" % i, file=sys.stderr)
                raise SystemExit(2)
            s = sum(new[i].values())
            if abs(s - 1.0) > 1e-5:
                if s <= 1e-12:
                    print("zero weight sum at vertex %d" % i, file=sys.stderr)
                    raise SystemExit(2)
                new[i] = {k: v / s for k, v in new[i].items()}
    if a.candidate != "W0":
        _set_mesh_weights(ob, new)
    report = {
        "candidate": a.candidate, "mesh": a.mesh, "vertices": nv,
        "region_vertices": len(region), "used_clusters": len(used_clusters),
        "changed_vertices": int(changed_vertices), "outside_region_changed": int(outside_changed),
        "max_weight_delta": round(float(max_delta), 6),
        "weight_fingerprint_before": _fingerprint(original),
        "weight_fingerprint_after": _fingerprint(new),
        "meta": meta,
        "region_cluster_worst_frames": [int(c.get("worst_frame", 0)) for c in used_clusters],
        "region_cluster_triangle_counts": [len(c.get("triangle_ids") or []) for c in used_clusters],
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
    if a.report:
        write_json(a.report, report, indent=2, allow_nan=True)
    print("CANDIDATE_REPORT " + json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
