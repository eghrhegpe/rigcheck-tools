# -*- coding: utf-8 -*-
"""pose_metrics.py — 一个姿态一张表：位移分布 + 边长伸长分布 + 最差点落在哪根骨

为什么要有（接 docs/1080 §八）：位移和伸长是两张表，各自都能把对方判死。
单骨转 θ 时任何顶点位移恒为 2L·sin(θ/2)（L=到骨的刚性半径），抬臂 90° 必然 ~379mm，
那是杠杆臂不是缺陷——所以位移只能回答"动不动得了"，裂口要靠伸长。
反过来伸长只看相邻顶点，硬权重能把它压到 p99=0.0mm，但边界一次性撕开 231.9mm。
**两张一起看，再加一句"最差点在哪根骨"**，才有判词。

伸长口径直接复用 `bind_views._edge_topo / _stretch`（9mm/1m 绝对线，与 glb_probe 的
gt_edge 同源），不另写一套——比值口径会被 0.1mm 级微小边放大成 24×/123×，读数没意义。

用法:
  blender -b rig.blend --python pose_metrics.py -- [--poses "thigh.L:0:30,head:0:30"]
                                                        [--gate-mm 0] [--json r.json]
  --poses  骨名:轴(0/1/2):角度，逗号分隔；默认打 5 个常见探针
  --gate-mm 伸长线；不给则按 9mm/1m × 身高
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import bpy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_POSES = "thigh.L:0:30,upper_arm.L:2:60,head:0:30,foot.L:0:25,hand.R:0:40"


def _parse(argv):
    o = {"poses": DEFAULT_POSES, "gate_mm": 0.0, "json": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--poses":
            o["poses"] = argv[i + 1]; i += 2; continue
        if a == "--gate-mm":
            o["gate_mm"] = float(argv[i + 1]); i += 2; continue
        if a == "--json":
            o["json"] = argv[i + 1]; i += 2; continue
        i += 1
    return o


def _nearest_bone(p, arm):
    from mathutils import Vector
    best, bn = 1e9, "-"
    for b in arm.data.bones:
        h = arm.matrix_world @ b.head_local
        t = arm.matrix_world @ b.tail_local
        v = t - h
        L2 = v.length_squared or 1e-9
        u = max(0.0, min(1.0, (Vector(p) - h).dot(v) / L2))
        d = (Vector(p) - (h + v * u)).length
        if d < best:
            best, bn = d, b.name
    return bn


def _dom_bone(ob, i):
    """该顶点权重最大的骨名；没有权重就返回 '-'（不拿最近骨顶替，避免把"没绑上"说成"绑到别处"）。"""
    try:
        gs = sorted(ob.data.vertices[i].groups, key=lambda g: -g.weight)
        return ob.vertex_groups[gs[0].group].name if gs else "-"
    except Exception:
        return "-"


def _topw(ob, i, k=2):
    """该顶点前 k 个权重（名字, 权重）。判词不能只给主导骨：topk=2 的次权重同样会动顶点，
    实测 thigh.L 30° 的最差边两端主导骨都是右腿——它们各自带了 0.2~0.4 的跨侧次权重。"""
    try:
        gs = sorted(ob.data.vertices[i].groups, key=lambda g: -g.weight)[:k]
        return [[ob.vertex_groups[g.group].name, round(g.weight, 3)] for g in gs]
    except Exception:
        return []


def main():
    import numpy as np
    from core.deform_stretch import edge_topo as _edge_topo, stretch as _stretch

    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = _parse(argv)
    meshes = [x for x in bpy.data.objects if x.type == "MESH"]
    arm = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
    ob = max(meshes, key=lambda x: len(x.data.vertices))
    rest = [ob.matrix_world @ v.co for v in ob.data.vertices]
    zs = sorted(p.z for p in rest)
    H = zs[int(0.998 * len(zs))] - zs[int(0.002 * len(zs))]
    gate = o["gate_mm"] or 9.0 * H
    topo = _edge_topo([ob], [np.array([[p.x, p.y, p.z] for p in rest], dtype=np.float64)])
    n_edges = len(topo[0][1]) if topo and topo[0] else 0
    print("POSEMETRIC rig=%s verts=%d edges=%d H=%.1fmm gate=%.1fmm" % (arm.name, len(rest), n_edges, H * 1000, gate))

    rec = {"rig": arm.name, "verts": len(rest), "edges": n_edges, "H_mm": round(H * 1000, 2),
           "gate_mm": round(gate, 2), "poses": {}}
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    for spec in o["poses"].split(","):
        bn, ax, deg = spec.split(":")
        for b in arm.pose.bones:
            b.rotation_mode = "XYZ"
            b.rotation_euler = (0, 0, 0)
        e = [0.0, 0.0, 0.0]
        e[int(ax)] = float(deg) * 3.141592653589793 / 180.0
        arm.pose.bones[bn].rotation_euler = e
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        m2 = ev.to_mesh()
        posed = [ev.matrix_world @ v.co for v in m2.vertices]
        disp = sorted((posed[i] - rest[i]).length * 1000.0 for i in range(len(rest)))
        pv, peak, over = _stretch(topo, [np.array([[p.x, p.y, p.z] for p in posed], dtype=np.float64)], gate)
        sv = pv[0]
        sv_sorted = sorted(float(x) for x in sv)   # _stretch 内部已换成 mm，别再乘一次
        worst_i = int(np.argmax(sv))
        # 最差**边**：顶点读数会把同一条边的两端各记一次，判词要的是"哪两个点被拆开多少"
        E, L0, _n0 = topo[0]
        p1a = np.array([[p.x, p.y, p.z] for p in posed], dtype=np.float64)
        d_edge = (np.linalg.norm(p1a[E[:, 0]] - p1a[E[:, 1]], axis=1) - L0) * 1000.0
        order = np.argsort(d_edge)[::-1][:5]
        edges_top = []
        for k in order:
            a, b = int(E[k, 0]), int(E[k, 1])
            ra, rb = rest[a], rest[b]
            edges_top.append({
                "edge": [a, b], "stretch_mm": round(float(d_edge[k]), 2),
                "rest_mm": [round(x * 1000, 1) for x in (ra.x, ra.y, ra.z)],
                "rest_gap_mm": round((ra - rb).length * 1000, 2),
                # 应变比才是跨件可比的量：绝对 mm 会被「这条边本来多长」放大/缩小
                "strain_x": round(float(d_edge[k]) / max(0.05, (ra - rb).length * 1000), 2),
                "z_frac": round(ra.z / H, 3),
                "bone": [_dom_bone(ob, a), _dom_bone(ob, b)],
                "weights": [_topw(ob, a), _topw(ob, b)]})
        # 最差点归哪根骨：直接看权重（比"最近骨"更接近判词要回答的问题）
        worst_bone = "-"
        try:
            gs = sorted(ob.data.vertices[worst_i].groups, key=lambda g: -g.weight)
            if gs:
                worst_bone = ob.vertex_groups[gs[0].group].name
        except Exception:
            worst_bone = _nearest_bone(posed[worst_i], arm)
        n = len(disp)
        row = {"deg": float(deg), "axis": int(ax),
               "disp": {"p50": disp[n // 2], "p95": disp[int(0.95 * n)], "p99": disp[int(0.99 * n)],
                        "max": disp[-1], "over4_pct": 100.0 * sum(1 for d in disp if d > 4) / n},
               "stretch": {"p99": sv_sorted[int(0.99 * n)], "max": peak,
                           "over_pct": 100.0 * over / max(1, n_edges), "over_edges": over},
               "worst": {"vertex": worst_i, "near_bone": worst_bone,
                         "stretch_mm": float(sv[worst_i])},
               "worst_edges": edges_top}
        rec["poses"][bn] = row
        print("POSEMETRIC %-12s %3d° 位移 p50=%5.1f p99=%6.1f max=%6.1f >4mm=%4.1f%% | "
              "伸长 p99=%6.1f max=%6.1f >线=%5.2f%%(%d边) | 最差顶点近 %s" % (
                  bn, float(deg), row["disp"]["p50"], row["disp"]["p99"], row["disp"]["max"],
                  row["disp"]["over4_pct"], row["stretch"]["p99"], row["stretch"]["max"],
                  row["stretch"]["over_pct"], over, worst_bone))
        we = edges_top[0]
        fmt = lambda ws: "+".join("%s %.2f" % (n, w) for n, w in ws) or "-"
        print("POSEMETRIC %-12s 最差边 #%d-#%d %.1fmm 间距%.1fmm 应变%.1f× z=%.2fH | %s ⟷ %s" % (
            bn, we["edge"][0], we["edge"][1], we["stretch_mm"], we["rest_gap_mm"], we["strain_x"], we["z_frac"],
            fmt(we["weights"][0]), fmt(we["weights"][1])))
        ev.to_mesh_clear()
    bpy.ops.object.mode_set(mode="OBJECT")
    if o["json"]:
        write_json(o["json"], rec, indent=1)
        print("POSEMETRIC json -> %s" % o["json"])
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
