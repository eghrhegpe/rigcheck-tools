# -*- coding: utf-8 -*-
"""hand_stub_del.py — 把多出来的那根指管整根删掉，并把洞口环收缩成一点（改拓扑）

    blender -b asset.blend -P _rigcheck/hand_stub_del.py -- \
        --side R [--part arm_R] [--expect 5] [--save out.blend] [--json o.json]

和 `hand_stub_mound.py` 的区别：那个是**不动拓扑的临时处置**（压成肉垫），这个是
**真的把多余指位去掉**——删掉该指管的全部面，洞口边界环用 `pointmerge` 塌成 1 个点封住。
后者改拓扑（顶点数会变），所以 `hand_geo_guard` 只能 SKIP，需要另配拓扑无关的判据。

为什么不走「切+桥接」（ADR 十九补九）：
  两管在蹼口共享同一张面，单个平面切开时 113 顶点那根**切边数为 0**（面全在平面同一侧），
  两个切口环凑不齐点数，`bridge_loops` 无从做起。并指要的是「把蹼加肥」，不是切平面。

口径提醒：改完必须同时报两个去重半径下的指管数——koharu R 实测 merge 10mm → 5 指、
merge 18mm（默认）→ 4 指（去重把拇指和邻指并了），只报一个数会误判「少指」。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from proc_io import write_json  # noqa: E402
from hand.hand_stub_common import parse_stub_options, pick_stub  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def _parse_options(o):
    out = parse_stub_options(o)
    out["merge_mode"] = str(o.get("merge-mode", "dist"))
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    opts = _parse_options(o)
    mmode = opts["merge_mode"]
    import bmesh
    from mathutils import Vector
    from core import pose_prims as ps
    import hand_views as hv
    from core import hand_finger_count as fc

    side = opts["side"]
    bone = "DEF-hand." + side
    pn = opts["part"] or fc.pick_part(bone, "arm_" + side)
    m = bpy.data.objects[pn]
    V = ps._co(m).astype(float)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges])
    hand = hv._hand_verts(m, bone)
    r = fc.count_side(side, pn, bone, merge_mode=mmode)
    tips = [int(np.argmin(np.linalg.norm(V - np.array(p), axis=1))) for _d, p in r["points"]]
    own, D = hv.geodesic_partition(V, E, hand, tips)
    counts = hv.counts_from_partition(own, np.isin(np.arange(len(V)), hand), tips)
    k, S = pick_stub(counts, own, hand, opts["expect"])
    if k is None:
        print("STUBDEL SKIP %s 指尖已是 %d" % (side, len(tips)))
        return 0

    nv0, np0 = len(m.data.vertices), len(m.data.polygons)
    bm = bmesh.new()
    bm.from_mesh(m.data)
    bm.verts.ensure_lookup_table()
    kill = [f for f in bm.faces if all(v.index in S for v in f.verts)]
    pre_ring = {e for f in kill for e in f.edges}
    bmesh.ops.delete(bm, geom=kill, context="FACES_KEEP_BOUNDARY")
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    ring_edges = [e for e in pre_ring if e.is_valid and e.is_boundary]
    ring_verts = sorted({v.index for e in ring_edges for v in e.verts})
    if len(ring_verts) < 6:
        print("STUBDEL SKIP 洞口环只有 %d 点，太小（可能不是独立指管）" % len(ring_verts))
        bm.free()
        return 0
    bmesh.ops.pointmerge(bm, verts=[bm.verts[i] for i in ring_verts],
                         merge_co=Vector(V[ring_verts].mean(0)))
    bmesh.ops.recalc_face_normals(bm, faces=[f for f in bm.faces if f.is_valid])
    bm.to_mesh(m.data)
    bm.free()
    m.data.update()

    tips10 = len(fc.count_side(side, pn, bone, 0.010)["points"])
    tips18 = len(fc.count_side(side, pn, bone, 0.018)["points"])
    tipsr = len(fc.count_side(side, pn, bone, merge_mode="ratio")["points"])
    res = {"side": side, "part": pn, "stub_part": k, "stub_verts": len(S),
           "faces_deleted": len(kill), "ring_verts": len(ring_verts),
           "verts": [nv0, len(m.data.vertices)], "polys": [np0, len(m.data.polygons)],
           "tips_merge10": tips10, "tips_merge18": tips18, "tips_ratio": tipsr}
    print("STUBDEL " + side + "｜stub#" + str(k) + " " + str(len(S)) + " 顶点｜删面 "
          + str(len(kill)) + "｜洞口环 " + str(len(ring_verts)) + " 点塌成 1｜顶点 "
          + str(nv0) + "→" + str(len(m.data.vertices)) + "｜指管 merge10=" + str(tips10)
          + " merge18=" + str(tips18))
    jp = opts["json"]
    if jp:
        write_json(jp, res, indent=1)
        print("STUBDEL json -> " + jp)
    sp = opts["save"]
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=sp)
        print("STUBDEL saved -> " + sp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
