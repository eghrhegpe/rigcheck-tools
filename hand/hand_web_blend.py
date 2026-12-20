# -*- coding: utf-8 -*-
"""hand_web_blend.py — 蹼区权重过渡（把跨指的拉伸摊平），并分类报 p95

    blender -b x.blend -P _rigcheck/hand_web_blend.py -- [--side R] [--rounds 6] \
        [--curl 20,20,20] [--save out.blend] [--json r.json]

为什么（ADR-009 §二十.93）：抓握的折叠不在关节，在**蹼**。20°/节时同指管内边 p95 1.24、
跨指蹼边 **2.06**；40° 时 1.81 vs **3.11**。加密（2.5×）与关节插环都救不动 p95，因为蹼边
两端挂在不同指骨上，指头一弯它必须被拉长——只能在蹼区做权重过渡，让剪切分摊到多条边上。

做法：对「指家族内顶点」做 N 轮 Laplacian 权重平滑（逐点归一，家族内总量守恒），
默认 6 轮；报三类边的 p95 分开看（同指 / 跨指蹼 / 掌-指）。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from proc_io import write_json  # noqa: E402
from hand.hand_chain_common import (  # noqa: E402
    classify_edge,
    mesh_chains,
    edge_neighbors,
    edge_lengths,
    edge_ratios,
    edge_kind_stats,
    smooth_weights_once,
)
from hand.hand_web_common import load_side_context  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def _parse_options(o):
    return {
        "side": str(o.get("side", "R")),
        "part": str(o.get("part", "")),
        "rounds": int(o.get("rounds", 6)),
        "curl": o.get("curl"),
        "save": str(o.get("save", "")),
        "json": o.get("json"),
    }


def _vertex_weights(m, i, gname):
    return {gname[g.group]: g.weight for g in m.data.vertices[i].groups if g.group in gname}


def _apply_smoothing(m, region, nb, rounds, gname):
    for _ in range(rounds):
        cur = {i: _vertex_weights(m, i, gname) for i in region}
        nxt = smooth_weights_once(cur, nb)
        for i, row in nxt.items():
            for k, wv in row.items():
                m.vertex_groups[k].add([i], wv, "REPLACE")


def _measure_deformation(arm, m, V, E, gname, hp, wc, side, deg):
    from mathutils import Matrix
    from core import mesh_guard as mg

    for b in arm.pose.bones:
        b.rotation_mode = "QUATERNION"
        b.matrix_basis = Matrix.Identity(4)
    for f in [b for b in arm.pose.bones if wc.is_finger(b.name, side)]:
        if deg:
            hp.curl_bone(f, deg)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = m.evaluated_get(dg).to_mesh()
    P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    m.evaluated_get(dg).to_mesh_clear()
    L0 = edge_lengths(V, E)
    L1 = edge_lengths(P, E)
    r = edge_ratios(L0, L1)
    chains = mesh_chains(m, gname)
    out = edge_kind_stats(r, E, chains)
    out["all_p95"] = round(float(np.percentile(r, 95)), 2)
    out["self_int"] = int(mg.near_nonadjacent(P, E, mg.moved_indices(V, P), 0.002))
    return out


def _print_summary(rounds, segs, before, after):
    if not (before and after):
        return
    print("WEB_BLEND %d 轮｜curl %s｜蹼 p95 %s→%s｜同指 %s→%s｜全 p95 %s→%s｜自交 %d" % (
        rounds, ",".join(str(x) for x in segs),
        (before.get("web") or {}).get("p95", "-"), (after.get("web") or {}).get("p95", "-"),
        (before.get("same") or {}).get("p95", "-"), (after.get("same") or {}).get("p95", "-"),
        before.get("all_p95", "-"), after.get("all_p95", "-"),
        after.get("self_int", 0)))


def _save_outputs(res, save_path, json_path):
    if save_path:
        res["saved"] = os.path.abspath(save_path)
        bpy.ops.wm.save_as_mainfile(filepath=res["saved"])
        print("WEB_BLEND saved " + res["saved"])
    if json_path:
        write_json(json_path, res, indent=1)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    opts = _parse_options(o)
    from core import finger_weight_rules as wc
    import hand_pose as hp

    side = opts["side"]
    ctx, err = load_side_context(side, opts["part"])
    if err:
        print("WEB_BLEND SKIP " + err)
        return 2
    part, m, arm, gname = ctx["part"], ctx["m"], ctx["arm"], ctx["gname"]

    rounds = opts["rounds"]
    V = hp.rest_co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    nb = edge_neighbors(E)
    chains = mesh_chains(m, gname)
    region = [i for i, c in enumerate(chains) if c is not None]

    segs = hp.parse_curl(opts["curl"])
    deg = segs[0] if len(set(segs)) == 1 else None
    before = _measure_deformation(arm, m, V, E, gname, hp, wc, side, deg) if deg is not None else {}
    _apply_smoothing(m, region, nb, rounds, gname)
    after = _measure_deformation(arm, m, V, E, gname, hp, wc, side, deg) if deg is not None else {}
    res = {"part": part, "side": side, "rounds": rounds, "curl": segs,
           "region": len(region), "before": before, "after": after}
    _print_summary(rounds, segs, before, after)
    _save_outputs(res, opts["save"], opts["json"])
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)