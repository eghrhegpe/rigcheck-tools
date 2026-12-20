# -*- coding: utf-8 -*-
"""hand_joint_ring.py — 在指关节处插支撑环（几何侧处置），并量屈曲卫生

    blender -b x.blend -P _rigcheck/hand_joint_ring.py -- [--side R] [--cuts 2] \
        [--half-window 0.008] [--curl 20,20,20] [--save out.blend] [--json r.json]

为什么：§二十.92 证明「整片加密」不救折叠（p95 不变、max 变大），因为拉伸集中在关节两侧那一圈边上。
这里只在关节平面附近选中「跨平面的边」做 1–2 刀细分，让关节能在两圈之间过渡，属于最小侵入的几何处置。
细分走 edit-mode 算子（保 deform 层；object-mode bmesh 会丢顶点组，踩过）。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from proc_io import write_json  # noqa: E402
from hand.hand_web_common import load_side_context, curl_fingers, evaluated_world  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def chain_split(pref, arm, side="R"):
    """把链上的骨按节号排序，返回 [(name, head, tail)] 与关节列表。"""
    bones = sorted([b for b in arm.data.bones if b.name.startswith(pref + ".")],
                   key=lambda b: b.name)
    pts = [(b.name, np.array(b.head_local, float), np.array(b.tail_local, float)) for b in bones]
    joints = [pts[i][2] for i in range(len(pts) - 1)]
    return pts, joints


def plane_select(mesh, joints, region, half_window):
    """返回需要细分的边：两端在关节平面异侧、且都在指区、到关节 < half_window。"""
    sel = []
    for e in mesh.edges:
        a, b = e.vertices
        if a not in region or b not in region:
            continue
        for j in joints:
            pa = np.array(mesh.vertices[a].co, float)
            pb = np.array(mesh.vertices[b].co, float)
            da = float(np.dot(pa - j["p"], j["n"]))
            db = float(np.dot(pb - j["p"], j["n"]))
            if abs(da) < half_window and abs(db) < half_window and da * db < 0:
                sel.append(e.index)
                break
    return sel


def _parse_options(o):
    return {
        "side": str(o.get("side", "R")),
        "part": str(o.get("part", "")),
        "cuts": int(o.get("cuts", 2)),
        "half_window": float(o.get("half-window", 0.008)),
        "curl": o.get("curl"),
        "save": str(o.get("save", "")),
        "json": o.get("json"),
    }


def weighted_region(vertices, gname, min_weight=0.05):
    """返回至少一个指骨组权重 > min_weight 的顶点下标集合（纯函数，单测用）。"""
    return {v.index for v in vertices
            if any(g.group in gname and g.weight > min_weight for g in v.groups)}


def joint_planes(prefs, arm, side="R"):
    """各指链相邻节切点与法线（关节点=前节 tail，法线=前后两节端点差归一化）。"""
    jl = []
    for pref in prefs:
        pts, joints = chain_split(pref, arm, side)
        for i, jp in enumerate(joints):
            d = pts[i + 1][2] - pts[i][2]
            n = d / (np.linalg.norm(d) + 1e-12)
            jl.append({"p": jp, "n": n})
    return jl


def _subdivide_ring(m, sel, cuts):
    bpy.context.view_layer.objects.active = m
    bpy.ops.object.mode_set(mode="EDIT")
    bm = __import__("bmesh").from_edit_mesh(m.data)
    bm.edges.ensure_lookup_table()
    sel_set = set(sel)
    for e in bm.edges:
        e.select = e.index in sel_set
    bm.select_flush(True)
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()


def _save_outputs(res, save_path, json_path):
    if save_path:
        res["saved"] = os.path.abspath(save_path)
        bpy.ops.wm.save_as_mainfile(filepath=res["saved"])
    if json_path:
        write_json(json_path, res, indent=1)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    opts = _parse_options(o)
    from core import finger_weight_rules as wc
    from core import mesh_guard as mg
    import hand_pose as hp

    side = opts["side"]
    ctx, err = load_side_context(side, opts["part"], require_groups=False)
    if err:
        print("JOINT_RING SKIP " + err)
        return 2
    part, m, arm, gname = ctx["part"], ctx["m"], ctx["arm"], ctx["gname"]
    V0 = hp.rest_co(m)
    cuts, hw = opts["cuts"], opts["half_window"]
    prefs = sorted({n.split(".")[0] for n in gname.values()})
    region = weighted_region(m.data.vertices, gname)
    v_before = len(m.data.vertices)

    jl = joint_planes(prefs, arm, side)
    sel = plane_select(m.data, jl, region, hw)
    res = {"part": part, "side": side, "joints": len(jl), "edges_selected": len(sel)}
    if not sel:
        print("JOINT_RING SKIP 没有跨关节平面的边（窗口 %.1fmm 太小？）" % (hw * 1000))
        return 2

    _subdivide_ring(m, sel, cuts)
    res["verts_before"] = v_before
    res["verts_after"] = len(m.data.vertices)
    w_kept = len(weighted_region(m.data.vertices, gname, 0.25))
    res["weighted_after"] = w_kept
    if w_kept < v_before * 0.5:
        print("JOINT_RING SKIP 细分把权重丢了（保留 %d / %d）" % (w_kept, v_before))
        return 2

    # 量屈曲卫生
    V1 = hp.rest_co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    segs = hp.parse_curl(opts["curl"])
    curl_fingers(arm, hp, wc, side, segs)
    P = evaluated_world(m)
    mv = mg.moved_indices(V1, P)
    st = mg.ratio_stats(V1, P, E, mv)
    si = int(mg.near_nonadjacent(P, E, mv, 0.002))
    res.update({"curl": segs, "p95": st["p95"], "max": st["max"], "self_int": si,
                "verdict": "PASS" if (st["p95"] <= 1.30 and si == 0) else "FAIL"})
    print("JOINT_RING 关节 %d｜选中边 %d｜顶点 %d→%d｜curl %s｜p95 %.2f× max %.2f× 自交 %d｜%s" % (
        len(jl), len(sel), v_before, len(m.data.vertices),
        ",".join(str(x) for x in segs), st["p95"], st["max"], si, res["verdict"]))
    _save_outputs(res, opts["save"], opts["json"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main() or 0)