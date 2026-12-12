#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""U1d 分件装配 · 通用工具：开口环配对 -> 桥接 -> 复测 -> 审计单

为什么单独成卡：U1c 只把小件摆到正确位置，摆完仍是两个分开的壳；把壳接成一体
（焊颈、接袖、接裙）是另一件事，判据也不同（环闭合 / 环长比 / 非流形 / 连通性），
不能靠一次性脚本手填壳索引。

用法（最少）：
  /home/user/bpyenv/bin/python _rigcheck/part_join.py \
      --head-obj 头4_副本-v2.obj --head-scale 0.505 --head-dz 0.6552 \
      --body-obj 下2_副本-v1.obj \
      --out-obj out/joined.obj --out-json out/join.json --out-png out/join_audit.png

多件：--extra-obj a.obj --extra-obj b.obj（按世界坐标直接参与配对）。

退出码：0 PASS / 3 前置检测 FAIL（不出几何） / 4 桥接后复测 FAIL（几何已写出供排查）
"""
import argparse
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
import limits as LIM
import json
import math
import os
import sys
from collections import defaultdict

import bpy
import bmesh
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Matrix, Vector


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--head-obj", required=True)
    p.add_argument("--body-obj", required=True)
    p.add_argument("--extra-obj", action="append", default=[])
    p.add_argument("--head-scale", type=float, default=1.0)
    p.add_argument("--head-dz", type=float, default=0.0)
    p.add_argument("--head-dx", type=float, default=0.0)
    p.add_argument("--head-dy", type=float, default=0.0)
    p.add_argument("--body-scale", type=float, default=1.0)
    p.add_argument("--out-obj", required=True)
    p.add_argument("--out-json", default=None)
    p.add_argument("--out-png", default=None)
    p.add_argument("--min-loop", type=int, default=8)
    p.add_argument("--max-loop", type=int, default=600)
    p.add_argument("--pair-dist", type=float, default=0.90,
                   help="两环中心距 /(r1+r2) 上限")
    p.add_argument("--pair-rad", type=float, default=1.80,
                   help="两环平均半径比上限（主判据）")
    p.add_argument("--pair-perim", type=float, default=3.00,
                   help="两环周长比上限（副判据，锯齿边界会虚高）")
    p.add_argument("--seam-stress", type=float, default=1.90,
                   help="桥接最长边 / 环平均边长 上限")
    p.add_argument("--crop-shell-n", type=int, default=None,
                   help="按壳顶点数选要切的壳（如颈柱 236）；比按环 z 稳，环常有多个")
    p.add_argument("--crop-body-z", type=float, default=None,
                   help="把身件颈柱壳在 z 处切开、丢掉下方（颈柱是简单柱，切出来是干净环）")
    p.add_argument("--crop-head-z", type=float, default=None,
                   help="先把头件皮肤壳在 z 处切开、丢掉下方颈管，再焊（解决颈口低于颈柱顶的长筒）")
    p.add_argument("--rings", default=None,
                   help="显式指定要桥接的两条环（按质心 z）：\"0.861:0.897\"；"
                        "自动配对在原始 Tripo 网格上不稳，定稿装配必须给这一项")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def import_obj(path, scale=1.0, dz=0.0, dx=0.0, dy=0.0):
    bpy.ops.wm.obj_import(filepath=path)
    ob = [o for o in bpy.context.selected_objects if o.type == "MESH"][0]
    ob.data.transform(ob.matrix_world)
    ob.matrix_world = Matrix.Identity(4)
    ob.data.transform(Matrix.Diagonal((scale, scale, scale, 1.0)))
    ob.data.transform(Matrix.Translation((dx, dy, dz)))
    ob.data.update()
    return ob


def obj_stats(ob):
    me = ob.data
    n = len(me.vertices)
    parent = list(range(n))

    def f(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in me.edges:
        u, v = f(e.vertices[0]), f(e.vertices[1])
        if u != v:
            parent[v] = u
    grp = defaultdict(int)
    for i in range(n):
        grp[f(i)] += 1
    big = max(grp.values()) if grp else 0
    return dict(verts=n, faces=len(me.polygons), shells=len(grp), max_shell=big,
                max_shell_share=round(big / n, 4) if n else 0)


def boundary_components(bm):
    """开口环提取：从任意开口边出发沿「最直延续」方向走环。
    纯连通域分组会把上下两圈口（如颈柱的两端）并成一个，所以必须按方向走。"""
    be = [e for e in bm.edges if len(e.link_faces) == 1]
    if not be:
        return []
    adj = defaultdict(list)
    for e in be:
        adj[e.verts[0]].append(e)
        adj[e.verts[1]].append(e)

    used = set()
    loops = []
    for e0 in be:
        if e0 in used:
            continue
        v_start = e0.verts[0]
        cur, v_from, v_cur = e0, v_start, e0.verts[1]
        verts, edges, closed = [v_start], [], False
        for _ in range(5000):
            used.add(cur)
            edges.append(cur)
            verts.append(v_cur)
            cand = [x for x in adj[v_cur] if x is not cur and x not in used]
            if not cand:
                closed = any(x is not cur for x in adj[v_cur])
                break
            d_in = (v_cur.co - v_from.co).normalized()
            best = max(cand, key=lambda x: (x.other_vert(v_cur).co - v_cur.co).normalized().dot(d_in))
            v_from, v_cur, cur = v_cur, best.other_vert(v_cur), best
            if v_cur is v_start:
                closed = True
                break
        vs = list(dict.fromkeys(verts))
        if len(vs) < 3:
            continue
        pts = [v.co for v in vs]
        c = sum(pts, Vector((0, 0, 0))) / len(pts)
        perim = sum((vs[k].co - vs[(k + 1) % len(vs)].co).length for k in range(len(vs)))
        r = sum((p - c).length for p in pts) / len(pts)
        nrm = Vector((0, 0, 0))
        for i in range(len(pts)):
            u, w = pts[i], pts[(i + 1) % len(pts)]
            nrm.x += (u.y - w.y) * (u.z + w.z)
            nrm.y += (u.z - w.z) * (u.x + w.x)
            nrm.z += (u.x - w.x) * (u.y + w.y)
        nrm = nrm.normalized() if nrm.length > 1e-9 else Vector((0, 0, 0))
        loops.append(dict(verts=vs, edges=edges, closed=closed, centroid=c,
                          perim=perim, rad=r, normal=nrm, n=len(vs)))
    return loops


def pair_score(la, lb):
    """以「实际缝隙」为主：绝对中心距 + 半径差，再加减周长/法向项。
    归一化到半径会把大环之间的远距离压小，实测会把脖子配到裙腰上。"""
    d = (la["centroid"] - lb["centroid"]).length
    dr = abs(la["rad"] - lb["rad"])
    per = abs(math.log(max(la["perim"], 1e-9) / max(lb["perim"], 1e-9)))
    nrm = la["normal"].dot(lb["normal"]) if la["normal"].length and lb["normal"].length else 0.0
    return d * 1000 + 0.5 * dr * 1000 + 50 * abs(math.log(
        max(la["rad"], 1e-9) / max(lb["rad"], 1e-9))) + 300 * max(0.0, nrm)


def bridge(bm, la, lb):
    """两环按极角排序后做「拉链」桥接：只推进一侧时出三角，两侧同进时合成四边形。
    只用已有顶点，不新增点；返回 (面数, 跳过数, 边长列表)。"""
    A = list(la["verts"])
    B = list(lb["verts"])
    if not A or not B:
        return 0, 0, []
    na, nb = len(A), len(B)
    j0 = min(range(nb), key=lambda k: (B[k].co - A[0].co).length)
    B = B[j0:] + B[:j0]
    nB = B

    def cum(vs):
        acc, out = 0.0, [0.0]
        for k in range(1, len(vs)):
            acc += (vs[k].co - vs[k - 1].co).length
            out.append(acc)
        acc += (vs[0].co - vs[-1].co).length
        if acc <= 1e-12:
            return [0.0] * len(vs)
        return [x / acc for x in out]

    ua, ub = cum(A), cum(nB)
    i, j, faces, skipped, seam = 0, 0, 0, 0, []
    while i < na or j < nb:
        s_a = ua[(i + 1) % na] if i + 1 < na else 1.0
        s_b = ub[(j + 1) % nb] if j + 1 < nb else 1.0
        if i < na and (j >= nb or (i + 1 >= na and ua[-1] + 1e-9 >= ub[min(j, nb - 1)])
                       or (i + 1 < na and s_a <= s_b)):
            tri = [A[i % na], A[(i + 1) % na], nB[j % nb]]
            i += 1
        else:
            tri = [A[i % na], nB[(j + 1) % nb], nB[j % nb]]
            j += 1
        try:
            f = bm.faces.new(tri)
        except Exception:
            skipped += 1
            continue
        if f.calc_area() < 1e-10:
            bm.faces.remove(f)
            skipped += 1
            continue
        faces += 1
        seam.extend(e.calc_length() for e in f.edges)

    # 三角条合并成四边形（失败也无妨，几何已闭合）
    try:
        tris = [f for f in bm.faces if len(f.verts) == 3 and f.calc_area() > 1e-10
                and all(v.index in {x.index for x in la["verts"]} | {x.index for x in lb["verts"]} for v in f.verts)]
        if tris:
            bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=3.0, angle_shape_threshold=1.2)
    except Exception as e:   # 合并失败不影响几何闭合，但要留一行，不静默吞
        print(f"  · 三角条合并跳过：{type(e).__name__}: {e}")
    return faces, skipped, seam


def main():
    a = parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    head = import_obj(a.head_obj, a.head_scale, a.head_dz, a.head_dx, a.head_dy)
    body = import_obj(a.body_obj, a.body_scale)
    extras = [import_obj(p) for p in a.extra_obj]
    for ob, nm in ((head, "SRC_HEAD"), (body, "SRC_BODY")):
        g = ob.vertex_groups.new(name=nm)
        g.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    head.name, body.name = "PART_HEAD", "PART_BODY"
    stat_h, stat_b = obj_stats(head), obj_stats(body)

    bpy.ops.object.select_all(action="DESELECT")
    for ob in [head, body] + extras:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
    ob = bpy.context.object
    ob.name = "joined"
    me = ob.data

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    zmin = min(v.co.z for v in bm.verts)
    zmax = max(v.co.z for v in bm.verts)
    split_z = (zmin + zmax) / 2.0

    gi_head = ob.vertex_groups["SRC_HEAD"].index
    gi_body = ob.vertex_groups["SRC_BODY"].index

    def owner(lp):
        for v in lp["verts"]:
            for g in me.vertices[v.index].groups:
                if g.group == gi_head:
                    return "head"
                if g.group == gi_body:
                    return "body"
        return "unknown"

    for which, zcut in (("head", a.crop_head_z), ("body", a.crop_body_z)):
      if zcut is not None:
        # 1) 找头侧皮肤壳（用 --rings 里的 head:z 定位，避免把辫子一起切掉）
        toks = (a.rings or "").split(":")
        za = float(toks[1]) if len(toks) == 4 and toks[0] == which else None
        part_loops = [l for l in boundary_components(bm) if owner(l) == which]
        if not part_loops:
            print(f"FAIL：crop 需要先能识别 {which} 件开口环", file=sys.stderr)
            raise SystemExit(2)
        target = min(part_loops, key=lambda l: abs(l["centroid"].z - za)) if za else \
            min(part_loops, key=lambda l: l["centroid"].z)
        # 2) 该环所属壳的所有几何
        n_all = len(bm.verts)
        par = list(range(n_all))

        def _f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for e in bm.edges:
            u, v = _f(e.verts[0].index), _f(e.verts[1].index)
            if u != v:
                par[v] = u
        if a.crop_shell_n:
            sizes = defaultdict(int)
            for v in bm.verts:
                sizes[_f(v.index)] += 1
            root = min(sizes, key=lambda r: abs(sizes[r] - a.crop_shell_n))
            roots = {root}
        else:
            roots = {_f(v.index) for v in target["verts"]}
        shell_faces = [f for f in bm.faces if all(_f(v.index) in roots for v in f.verts)]
        geom = list({v for f in shell_faces for v in f.verts}) + \
               list({e for f in shell_faces for e in f.edges}) + shell_faces
        res = bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6,
                                     plane_co=(0.0, 0.0, zcut),
                                     plane_no=(0.0, 0.0, 1.0), clear_inner=True)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        print(f"crop {which}: {len(shell_faces)} 面，切于 z={zcut}", file=sys.stderr)

    loops = boundary_components(bm)
    n_boundary_before = sum(len(l["edges"]) for l in loops)
    nonmanifold_before = sum(1 for e in bm.edges if len(e.link_faces) > 2)

    cand = []
    for i, la in enumerate(loops):
        if not (a.min_loop <= la["n"] <= a.max_loop) or la["rad"] < 0.008:
            continue
        for j, lb in enumerate(loops):
            if j <= i:
                continue
            same_part = owner(la) == owner(lb)
            if same_part and (la["rad"] < 0.020 or lb["rad"] < 0.020):
                continue
            d = (la["centroid"] - lb["centroid"]).length
            rs = la["rad"] + lb["rad"]
            if rs <= 1e-9:
                continue
            pr = max(la["perim"], 1e-9) / max(lb["perim"], 1e-9)
            pr = max(pr, 1 / pr)
            rratio = max(la["rad"], 1e-9) / max(lb["rad"], 1e-9)
            rratio = max(rratio, 1 / rratio)
            # 判配对用「平均半径」而不是周长：原始边界常带锯齿，周长会被放大 1.5–3 倍
            if same_part and d < 0.002:
                continue
            if (d / rs) <= a.pair_dist and rratio <= a.pair_rad and pr <= a.pair_perim:
                cand.append((pair_score(la, lb), i, j, d, pr))
    cand.sort(key=lambda t: t[0])

    used, pairs = set(), []
    if a.rings:
        toks = a.rings.split(":")
        oa, ob, za, zb = None, None, None, None
        if len(toks) == 4:
            oa, za, ob, zb = toks[0], float(toks[1]), toks[2], float(toks[3])
        elif len(toks) == 2:
            za, zb = float(toks[0]), float(toks[1])
        else:
            print("--rings 只接受 '0.861:0.864' 或 'head:0.861:body:0.864'", file=sys.stderr)
            raise SystemExit(2)
        cand_a = [k for k, l in enumerate(loops) if oa is None or owner(l) == oa]
        cand_b = [k for k, l in enumerate(loops) if ob is None or owner(l) == ob]
        if not cand_a or not cand_b:
            print("FAIL：--rings 指定的件里没有开口环", file=sys.stderr)
            raise SystemExit(2)
        ia = min(cand_a, key=lambda k: abs(loops[k]["centroid"].z - za))
        ib = min(cand_b, key=lambda k: abs(loops[k]["centroid"].z - zb))
        la, lb = loops[ia], loops[ib]
        d = (la["centroid"] - lb["centroid"]).length
        pr = max(la["perim"], lb["perim"]) / max(min(la["perim"], lb["perim"]), 1e-9)
        pairs.append((la, lb, pair_score(la, lb), d, pr))
    else:
        for sc, i, j, d, pr in cand:
            if i in used or j in used:
                continue
            used.add(i)
            used.add(j)
            pairs.append((loops[i], loops[j], sc, d, pr))

    pre_fail = []
    if not pairs:
        pre_fail.append("P4_NO_PAIR：没有通过 中心距/周长比 约束的环对")
    junction_rings = sum(1 for la, lb, *_ in pairs if not (la["closed"] and lb["closed"]))

    pairs_report, seam_all, bridge_faces = [], [], 0
    if not pre_fail and not a.dry_run:
        for la, lb, sc, d, pr in pairs:
            nf, skip, seam = bridge(bm, la, lb)
            bridge_faces += nf
            seam_all.extend(seam)
            pairs_report.append(dict(
                a_owner=owner(la), b_owner=owner(lb),
                a_n=la["n"], b_n=lb["n"],
                a_perim_mm=round(la["perim"] * 1000, 2), b_perim_mm=round(lb["perim"] * 1000, 2),
                dist_mm=round(d * 1000, 2), perim_ratio=round(pr, 3), score=round(sc, 3),
                faces=nf, skipped=skip,
                seam_mean_mm=round(sum(seam) / len(seam) * 1000, 3) if seam else None,
                seam_max_mm=round(max(seam) * 1000, 3) if seam else None,
            ))
    elif pre_fail:
        pairs_report = [dict(a_owner=owner(la), b_owner=owner(lb), a_n=la["n"], b_n=lb["n"],
                             dist_mm=round(d * 1000, 2), perim_ratio=round(pr, 3),
                             faces=0, skipped=0) for la, lb, sc, d, pr in pairs]

    nonmanifold = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    boundary_after = sum(1 for e in bm.edges if len(e.link_faces) == 1)

    n = len(bm.verts)
    parent = list(range(n))

    def f(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in bm.edges:
        u, v = f(e.verts[0].index), f(e.verts[1].index)
        if u != v:
            parent[v] = u
    grp = defaultdict(int)
    for i in range(n):
        grp[f(i)] += 1
    max_shell = max(grp.values())

    # 释放 bmesh 前把环坐标固化下来（图与报告都靠它）
    ring_snap = []
    for la, lb, *_ in pairs:
        ring_snap.append((
            [(v.co.copy(), v.index) for v in la["verts"]], la["centroid"].copy(),
            [(v.co.copy(), v.index) for v in lb["verts"]], lb["centroid"].copy(),
            la["n"], lb["n"], la["perim"], lb["perim"],
        ))
    ring_edges_obj = [e for la, lb, *_ in pairs for e in (list(la["edges"]) + list(lb["edges"]))]
    ring_edge_idx = [[e.verts[0].index, e.verts[1].index] for e in ring_edges_obj]
    ring_left = sum(1 for e in ring_edges_obj if len(e.link_faces) == 1)

    bm.to_mesh(me)
    bm.free()
    me.update()

    os.makedirs(os.path.dirname(os.path.abspath(a.out_obj)), exist_ok=True)
    with open(a.out_obj, "w", encoding="utf-8") as fh:
        fh.write("# part_join.py (U1d)\n")
        fh.write(f"# head={os.path.basename(a.head_obj)} scale={a.head_scale} dz={a.head_dz} dx={a.head_dx}\n")
        for v in me.vertices:
            fh.write(f"v {v.co.x:.6f} {v.co.y:.6f} {v.co.z:.6f}\n")
        for pp in me.polygons:
            fh.write("f " + " ".join(str(i + 1) for i in pp.vertices) + "\n")

    seam_max = max(seam_all) if seam_all else 0.0
    ring_edge_mean = 0.0
    if pairs:
        ring_edge_mean = (pairs[0][0]["perim"] / pairs[0][0]["n"] +
                          pairs[0][1]["perim"] / pairs[0][1]["n"]) / 2
    stress = (seam_max / ring_edge_mean) if ring_edge_mean else 0.0
    remain_expected = max(0, n_boundary_before - sum(la["n"] + lb["n"] for la, lb, *_ in pairs))

    fail = list(pre_fail)
    if not fail:
        if bridge_faces == 0:
            fail.append("P5_NO_FACE：环配对成功但未生成桥接面")
        nm_delta = nonmanifold - nonmanifold_before
        if nm_delta > 0:
            fail.append(f"R1_NONMANIFOLD：桥接新增 {nm_delta} 条非流形边（总计 {nonmanifold}）")
        if ring_left:
            fail.append(f"R2_BOUNDARY：环上仍有 {ring_left} 条开口边（应全部被桥接面吃掉）")
        if ring_edge_mean and stress > a.seam_stress:
            fail.append(f"R3_STRESS：最长桥接边 {seam_max*1000:.1f}mm = {stress:.2f}× 环平均边长")

    verdict = "PASS" if not fail else "FAIL"
    table_rows = [
        ("头件 顶点 / 壳", f"{stat_h['verts']} / {stat_h['shells']}", "—", "INFO"),
        ("身件 顶点 / 壳", f"{stat_b['verts']} / {stat_b['shells']}", "—", "INFO"),
        ("开口环总数", len(loops), f"关注 {a.min_loop}–{a.max_loop} 点", "INFO"),
        ("配对组数", len(pairs), "≥1", "PASS" if pairs else "FAIL"),
        ("桥接面数", bridge_faces, f">0（跳过 {sum(r['skipped'] for r in pairs_report)} 条）",
         "PASS" if bridge_faces else "FAIL"),
        ("桥接边长 均值 / 最大 (mm)",
         f"{(sum(seam_all)/len(seam_all)*1000 if seam_all else 0):.1f} / {seam_max*1000:.1f}"
         f" = {stress:.2f}× 环均边", f"≤{a.seam_stress:.1f}×",
         "PASS" if bridge_faces and stress <= a.seam_stress else "FAIL"),
        ("非流形边（新增）", f"{nonmanifold - nonmanifold_before}（输入自带 {nonmanifold_before}，总 {nonmanifold}）",
         "新增 =0", "PASS" if nonmanifold - nonmanifold_before == 0 else "FAIL"),
        ("配对环残留开口边", ring_left, "=0（全部被桥接面吃掉）",
         "PASS" if ring_left == 0 else "FAIL"),
        ("最大连通壳占比", f"{max_shell}/{n} = {max_shell/n*100:.1f}%", "≥80%",
         "PASS" if not LIM.over("part_join", "shell_share", max_shell / n) else "WARN"),
    ]

    payload = dict(
        tool="part_join.py", stage="U1d",
        inputs=dict(head=os.path.basename(a.head_obj), body=os.path.basename(a.body_obj),
                    head_scale=a.head_scale, head_dz=a.head_dz, head_dx=a.head_dx, head_dy=a.head_dy),
        head_stat=stat_h, body_stat=stat_b,
        loops=len(loops), boundary_edges_before=n_boundary_before,
        pairs=pairs_report, bridge_faces=bridge_faces,
        seam_mean_mm=round(sum(seam_all) / len(seam_all) * 1000, 3) if seam_all else None,
        seam_max_mm=round(seam_max * 1000, 3),
        stress=round(stress, 3) if stress else None,
        nonmanifold=nonmanifold, boundary_after=boundary_after,
        remain_expected=remain_expected, max_shell=max_shell, total_verts=n,
        verdict=verdict, fails=fail, out_obj=os.path.abspath(a.out_obj),
    )
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    if a.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(a.out_json)), exist_ok=True)
        write_json(a.out_json, payload, indent=1)

    if a.out_png:
        ring_idx = set()
        for a_pts, a_c, b_pts, b_c, *_ in ring_snap:
            ring_idx |= {i for _, i in a_pts} | {i for _, i in b_pts}
        ring_tuples = {me.vertices[i].co.to_tuple() for i in ring_idx}
        all_edges, bridge_edges = [], []
        for e in me.edges:
            u, v = me.vertices[e.vertices[0]].co, me.vertices[e.vertices[1]].co
            if u.to_tuple() in ring_tuples and v.to_tuple() in ring_tuples:
                continue
            all_edges.append([u.x, u.z, v.x, v.z])
        for pp in me.polygons:
            vi = list(pp.vertices)
            if len(vi) == 4 and all(i in ring_idx for i in vi):
                for k in range(4):
                    u, v = me.vertices[vi[k]].co, me.vertices[vi[(k + 1) % 4]].co
                    bridge_edges.append([u.x, u.z, v.x, v.z])
        ring_marks = []
        for a_pts, a_c, b_pts, b_c, a_n, b_n, a_p, b_p in ring_snap:
            ring_marks.append([[[p.x, p.z] for p, _ in a_pts], "#1e88e5",
                               f"{a_n}点 z={a_c.z:.3f} 周长{a_p*1000:.0f}mm"])
            ring_marks.append([[[p.x, p.z] for p, _ in b_pts], "#d81b60",
                               f"{b_n}点 z={b_c.z:.3f} 周长{b_p*1000:.0f}mm"])
        xs = [v.co.x for v in me.vertices]
        zs = [v.co.z for v in me.vertices]
        side = dict(all_edges=all_edges, bridge_edges=bridge_edges, ring_marks=ring_marks,
                    seam_mm=[x * 1000 for x in seam_all], table_rows=[list(r) for r in table_rows],
                    verdict=verdict, note=os.path.basename(a.out_obj),
                    xr=[min(xs) - 0.02, max(xs) + 0.02], zr=[min(zs) - 0.02, max(zs) + 0.02],
                    metrics=dict(verdict=verdict), bridge_faces=bridge_faces)
        side_path = os.path.splitext(a.out_json or (a.out_obj + ".json"))[0] + ".rings.json"
        write_json(side_path, side)
        audit_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "part_join_audit.py")
        if os.path.exists(audit_py):
            import subprocess
            subprocess.run(["python3", audit_py, side_path, a.out_json or side_path,
                            a.out_png], check=False)
        else:
            print(f"WARN 未找到 {audit_py}，跳过审计单", file=sys.stderr)

    print(("FAIL: " + "; ".join(fail)) if fail else "PASS", file=sys.stderr)
    sys.exit(0 if not fail else (3 if pre_fail else 4))


if __name__ == "__main__":
    main()
