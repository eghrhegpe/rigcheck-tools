# -*- coding: utf-8 -*-
"""hand_web_cut.py — 分离蹼（切掉跨指蹼面），量抓握是否因此变干净

    blender -b x.blend -P _rigcheck/hand_web_cut.py -- [--side R] [--curl 20,20,20] \
        [--fill] [--save out.blend] [--json r.json]

为什么（ADR-009 §二十.93）：折叠压在跨指蹼边（20°/节 p95 2.06，同指仅 1.24）。蹼两端挂不同
指骨，指一弯必被拉长，这一档只能靠权重过渡摊平，视觉仍挤。这里直接做「蹼面切除」实验：
删掉顶点分属 ≥2 条指链的面，让手指成为独立筒，看 p95 能否归位、自交是否消失。

`--fill` 尝试用 holes_fill 补切口（切口环常不闭合，多数情况补不上，属已知限制）。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from core import limits as LIM
from proc_io import write_json  # noqa: E402
from hand.hand_chain_common import (  # noqa: E402
    mesh_chains,
    edge_lengths,
    edge_ratios,
    edge_kind_stats,
)
from hand.hand_web_common import load_side_context  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def is_web_face(labels):
    """一个面上的顶点所属链标签（None=无指权重）；出现 ≥2 条不同指链 → 蹼面。"""
    seen = {x for x in labels if x is not None}
    return len(seen) >= 2


def _parse_options(o):
    return {
        "side": str(o.get("side", "R")),
        "part": str(o.get("part", "")),
        "fill": bool(o.get("fill")),
        "curl": o.get("curl"),
        "save": str(o.get("save", "")),
        "json": o.get("json"),
    }


def _cut_web_faces(m, chains, fill):
    import bmesh

    faces_before = len(m.data.polygons)
    bm = bmesh.new()
    bm.from_mesh(m.data)
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    bm.faces.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        cs = [chains[v.index] if v.index < len(chains) else None for v in f.verts]
        if is_web_face(cs):
            kill.append(f)
    n_kill = len(kill)
    bmesh.ops.delete(bm, geom=kill, context="FACES_ONLY")
    if fill:
        try:
            bmesh.ops.holes_fill(bm, edges=bm.edges, sides=8)
        except RuntimeError:
            print("WEB_CUT 补面失败（切口环不闭合）")
    bm.to_mesh(m.data)
    bm.free()
    m.data.update()
    return faces_before, n_kill


def _curled_coords(arm, m, hp, wc, side, segs):
    from mathutils import Matrix

    for b in arm.pose.bones:
        b.rotation_mode = "QUATERNION"
        b.matrix_basis = Matrix.Identity(4)
    for f in [b for b in arm.pose.bones if wc.is_finger(b.name, side)]:
        k = {".01": 0, ".02": 1, ".03": 2}.get("." + f.name.split(".")[1])
        if k is not None and abs(segs[k]) > 1e-6:
            hp.curl_bone(f, segs[k])
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = m.evaluated_get(dg).to_mesh()
    P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    m.evaluated_get(dg).to_mesh_clear()
    return P


def _measure_after(V1, P, E, L0, chains, mg):
    L1 = edge_lengths(P, E)
    r = edge_ratios(L0[:len(L1)], L1)
    # 口径与 hand_pose/mesh_guard 对齐：只算动过的边。全边（含几千条静止边）会把 p95 压低
    # （本件实测 1.10 vs 1.25），和历史的 1.09 是同一个坑。
    mv = mg.moved_indices(V1, P)
    ro = np.array([r[k] for k, (a, b) in enumerate(E) if int(a) in mv or int(b) in mv]) \
        if len(mv) else r
    out = edge_kind_stats(r, E, chains)
    out.pop("web", None)                       # 切完理论应为空
    out["all_p95"] = round(float(np.percentile(ro, 95)), 2)
    out["self_int"] = int(mg.near_nonadjacent(P, E, mv, 0.002))
    return out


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
    ctx, err = load_side_context(side, opts["part"])
    if err:
        print("WEB_CUT SKIP " + err)
        return 2
    part, m, arm, gname = ctx["part"], ctx["m"], ctx["arm"], ctx["gname"]

    V0 = hp.rest_co(m)
    chains = mesh_chains(m, gname)
    E0 = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    L0 = edge_lengths(V0, E0)
    faces_before, n_kill = _cut_web_faces(m, chains, opts["fill"])
    res = {"part": part, "faces_before": faces_before, "faces_killed": n_kill,
           "faces_after": len(m.data.polygons), "side": side}

    # 量屈曲（切完拓扑变了，静止参照同步换成新坐标）
    V1 = hp.rest_co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    segs = hp.parse_curl(opts["curl"])
    P = _curled_coords(arm, m, hp, wc, side, segs)
    out = _measure_after(V1, P, E, L0, chains, mg)
    out["curl"] = segs
    out["verdict"] = "FAIL" if LIM.over("hand_web_cut", "web_p95", out["all_p95"]) else "PASS"
    res.update(out)
    print("WEB_CUT 切面 %d（%d→%d）｜curl %s｜同指 p95 %s｜全 p95 %s｜自交 %d｜%s" % (
        n_kill, faces_before, len(m.data.polygons), ",".join(str(x) for x in segs),
        (out.get("same") or {}).get("p95", "-"), out["all_p95"], out["self_int"], out["verdict"]))
    _save_outputs(res, opts["save"], opts["json"])
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main() or 0)