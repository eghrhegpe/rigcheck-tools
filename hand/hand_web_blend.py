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
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def classify_edge(ca, cb):
    """ca/cb 为两端所属指链前缀（None=无指权重）：same / web / palm / other。"""
    if ca is not None and cb is not None:
        return "same" if ca == cb else "web"
    if ca is not None or cb is not None:
        return "palm"
    return "other"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    from weight import weight_cross as wc
    import hand_pose as hp

    side = str(o.get("side", "R"))
    part = str(o.get("part", ""))
    if not part:
        import finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if m is None or arm is None:
        print("WEB_BLEND SKIP 缺件或缺手骨")
        return 2
    gname = {m.vertex_groups[b.name].index: b.name for b in arm.data.bones
             if b.name in m.vertex_groups and wc.is_finger(b.name, side)}
    if not gname:
        print("WEB_BLEND SKIP 没有指骨权重")
        return 2

    rounds = int(o.get("rounds", 6))
    V = hp.rest_co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    nb = {}
    for a, b in E:
        nb.setdefault(int(a), set()).add(int(b))
        nb.setdefault(int(b), set()).add(int(a))

    def chain_of(i):
        best, bw = None, 0.0
        for g in m.data.vertices[i].groups:
            if g.group in gname and g.weight > bw:
                best, bw = gname[g.group], g.weight
        return best.split(".")[0] if bw > 0.05 else None

    region = [i for i in range(len(V)) if chain_of(i) is not None]

    def weights(i):
        return {gname[g.group]: g.weight for g in m.data.vertices[i].groups if g.group in gname}

    def measure(deg):
        from mathutils import Matrix
        from mesh import mesh_guard as mg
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
        L0 = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
        L1 = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1)
        r = np.maximum(L1 / np.maximum(L0, 1e-9), L0 / np.maximum(L1, 1e-9))
        ch = {i: chain_of(i) for i in range(len(V))}
        out = {}
        for kind in ("same", "web", "palm"):
            t = np.array([r[k] for k, (a, b) in enumerate(E)
                          if classify_edge(ch[int(a)], ch[int(b)]) == kind])
            if len(t):
                out[kind] = {"n": int(len(t)), "p95": round(float(np.percentile(t, 95)), 2),
                             "max": round(float(t.max()), 2)}
        out["all_p95"] = round(float(np.percentile(r, 95)), 2)
        out["self_int"] = int(mg.near_nonadjacent(P, E,
                                                  mg.moved_indices(V, P), 0.002))
        return out

    segs = hp.parse_curl(o.get("curl"))
    deg = segs[0] if len(set(segs)) == 1 else None
    before = measure(deg) if deg is not None else {}
    for _ in range(rounds):
        cur = {i: weights(i) for i in region}
        for i in region:
            acc = dict(cur[i])
            n = 1.0
            for j in nb.get(i, ()):
                for k, wv in cur.get(j, {}).items():
                    acc[k] = acc.get(k, 0.0) + wv
                n += 1.0
            s = sum(acc.values())
            if s <= 1e-9:
                continue
            for k in cur[i]:
                if k not in acc:
                    m.vertex_groups[k].add([i], 0.0, "REPLACE")
            for k, wv in acc.items():
                m.vertex_groups[k].add([i], wv / s, "REPLACE")
    after = measure(deg) if deg is not None else {}
    res = {"part": part, "side": side, "rounds": rounds, "curl": segs,
           "region": len(region), "before": before, "after": after}
    if before and after:
        print("WEB_BLEND %d 轮｜curl %s｜蹼 p95 %s→%s｜同指 %s→%s｜全 p95 %s→%s｜自交 %d" % (
            rounds, ",".join(str(x) for x in segs),
            (before.get("web") or {}).get("p95", "-"), (after.get("web") or {}).get("p95", "-"),
            (before.get("same") or {}).get("p95", "-"), (after.get("same") or {}).get("p95", "-"),
            before.get("all_p95", "-"), after.get("all_p95", "-"),
            after.get("self_int", 0)))
    sp = str(o.get("save", ""))
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(sp))
        res["saved"] = os.path.abspath(sp)
        print("WEB_BLEND saved " + res["saved"])
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
