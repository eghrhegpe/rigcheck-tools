"""worst_edges.py — 定位形变最坏的边到底在哪、两端绑了什么骨

    blender -b asset.blend --python worst_edges.py -- --bone chest --axis X --deg 15 --top 8 [--out r.json [--quiet]]

147 A1 口径对齐（此前绕开 riglib 的三处偏差全修）：
- 骨架/网格用 riglib.pick_armature + mesh_children（旧版 next() 自挑，多网格资产只量一个）
- 开量前 neutralize_double_deform（旧版不中和，双重形变资产读数翻倍）
- 阈值用 rigcheck_util.gate_mm（身高 × 0.9%，旧版硬编码 9mm，1.6m 角色真 gate ≈14.4mm）

R43-F7：`--out` 机读出口。此前唯一出口是 print，run.py 的 DIGEST 用
`("BONE ", "EDGES ", "d=", "OVER_LIMIT", " | ")` 子串抓摘要——改文案即静默断掉。
文本通道照旧保留，JSON 才是交付判据通道。
同一轮顺手把 args() 的 13 行手写 kv 解析换成 rigcheck_util.parse_kv_argv
（R9-F2 收敛清单里漏掉的第 19 处变体；本变体不认纯开关、`--deg -45` 会吃掉负号）。
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix  # noqa: F401  （留作摆姿扩展；当前 rotation_euler 直写）

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from riglib import (clear_pose, edge_lengths, mesh_children,  # noqa: E402
                    neutralize_double_deform, pick_armature)
from rigcheck_util import edge_delta_mm, gate_mm, parse_kv_argv  # noqa: E402

WORST_EDGES_REV = 1   # 判据版本（随 --out 读数固化，R43-F7）


def args():
    kv = parse_kv_argv()
    return (kv.get("bone", "chest"), kv.get("axis", "X"),
            float(kv.get("deg", 15)), int(kv.get("top", 8)),
            kv.get("out"), "quiet" in kv)


def _world_co(ob, dg):
    """evaluated mesh 的世界坐标顶点（numpy Nx3）"""
    eo = ob.evaluated_get(dg)
    me = eo.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    eo.to_mesh_clear()
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world, dtype=np.float64)
    return co @ mw[:3, :3].T + mw[:3, 3]


def main():
    bone_name, axis, deg, top, out, quiet = args()
    doc = {"tool_rev": WORST_EDGES_REV, "bone": bone_name, "axis": axis, "deg": deg, "top": top}
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    if bone_name not in arm.pose.bones:
        print(f"BONE_NOT_FOUND {bone_name}（骨架 {arm.name}）")
        return 2
    # 与 probe_deform 同款：双重形变中和后再量，否则读数翻倍（丛雨 530 vs 287mm 实测）
    fixed = neutralize_double_deform(meshes)
    if fixed:
        print(f"DOUBLE_DEFORM 已中和: {', '.join(fixed)}")

    # rest 快照（全部绑定网格；联合包围盒口径与 probe_deform 一致）
    parts = []
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for ob in meshes:
        me = ob.data
        nv, ne = len(me.vertices), len(me.edges)
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ed = np.empty(ne * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        wco = co @ mw[:3, :3].T + mw[:3, 3]
        lo = np.minimum(lo, wco.min(axis=0))
        hi = np.maximum(hi, wco.max(axis=0))
        # 主导骨按名字映射顶点组（AGENTS 硬规矩：组索引 ≠ 骨序号）
        names = [g.name for g in ob.vertex_groups]
        dom = np.full(nv, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            dom[v.index] = best
        parts.append(dict(ob=ob, mw=mw, ed=ed, base=edge_lengths(wco, ed),
                          dom=dom, names=names))

    height = float(hi[2] - lo[2])
    gate = gate_mm(height)
    doc.update({"arm": arm.name, "height_m": height, "gate_mm": round(float(gate), 2),
               "meshes": [p["ob"].name for p in parts]})
    if not quiet:
        print(f"ASSET {arm.name} height={height:.3f}m gate={gate:.1f}mm meshes={[p['ob'].name for p in parts]}")

    clear_pose(arm)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    rest = {p["ob"].name: _world_co(p["ob"], dg) for p in parts}

    pb = arm.pose.bones[bone_name]
    e = [0.0, 0.0, 0.0]
    e["XYZ".index(axis)] = np.deg2rad(deg)
    pb.rotation_euler = e
    bpy.context.view_layer.update()
    dg.update()

    signed, deltas, dom_all, ed_all, mesh_of, part_of = [], [], [], [], [], []
    off = 0
    for pi, p in enumerate(parts):
        n = len(p["base"])
        posed = _world_co(p["ob"], dg)
        ln = edge_lengths(posed, p["ed"])
        signed.append((ln - p["base"]) * 1000.0)      # 仅用于显示方向（负=被压短）
        deltas.append(edge_delta_mm(ln, p["base"]))   # 判据/排序口径（R38-F15）
        dom_all.append(p["dom"])
        ed_all.append(p["ed"] + off)
        mesh_of.extend([p["ob"].name] * n)
        part_of.extend([pi] * n)
        off += n
    # R38-F15：判据/排序用**绝对**增量（压缩也计正）；显示保留符号（负=被压短）。
    # 带符号口径下压缩边全被当「没超线」，压缩型撕裂在骨归因里整类消失。
    sgn = np.concatenate(signed)
    delta = np.concatenate(deltas)
    dom_all = np.concatenate(dom_all)
    ed_all = np.concatenate(ed_all)

    def gname(pi, gi):
        return parts[pi]["names"][gi] if gi >= 0 else None

    order = np.argsort(-delta)[:top]
    over = delta > gate
    # 打印顺序与 R43 前一致（BONE → EDGES → 逐边 → OVER_LIMIT）：
    # run.py 的 DIGEST 按行序抓摘要，重排顺序会静默改变摘要内容。
    if not quiet:
        print(f"BONE {bone_name} {axis}{deg:+g}°  rest_height_z={height:.3f}m  gate={gate:.1f}mm")
        print(f"EDGES total={len(delta)}  >gate({gate:.1f}mm)={int(over.sum())} "
              f"({100.0 * over.sum() / max(1, len(delta)):.2f}%)  >2×gate={int((delta > 2 * gate).sum())}"
              f"  判据=|Δ|（含压缩）")
    top_rows = []
    for i in order:
        a, b = int(ed_all[i][0]), int(ed_all[i][1])
        pi = part_of[i]
        row = {"delta_mm": round(float(delta[i]), 2), "signed_mm": round(float(sgn[i]), 2),
               "mesh": mesh_of[i], "vert_a": a, "vert_b": b,
               "bone_a": gname(pi, int(dom_all[a])), "bone_b": gname(pi, int(dom_all[b]))}
        top_rows.append(row)
        if not quiet:
            print(f"  d={sgn[i]:+8.2f}mm  |d|={delta[i]:.2f}  mesh={mesh_of[i]}  "
                  f"gA={row['bone_a']} gB={row['bone_b']}")
    # 按主导骨对统计超线边
    pairs = {}
    for i in np.nonzero(over)[0]:
        pi = part_of[i]
        ka = gname(pi, int(dom_all[ed_all[i, 0]]))
        kb = gname(pi, int(dom_all[ed_all[i, 1]]))
        key = tuple(sorted([str(ka), str(kb)]))
        pairs[key] = pairs.get(key, 0) + 1
    pair_rows = [{"bone_a": k[0], "bone_b": k[1], "over_edges": v}
                 for k, v in sorted(pairs.items(), key=lambda kv: -kv[1])]
    doc.update({
        "edges_total": int(len(delta)),
        "over_gate": int(over.sum()),
        "over_gate_pct": round(100.0 * over.sum() / max(1, len(delta)), 2),
        "over_2x_gate": int((delta > 2 * gate).sum()),
        "criterion": "|Δ| 绝对增量（含压缩，R38-F15）",
        "worst_edges": top_rows,
        "over_limit_by_bone_pair": pair_rows,
    })
    if not quiet:
        print("OVER_LIMIT_BY_BONE_PAIR")
        for r in pair_rows[:10]:
            print(f"  {r['bone_a']} | {r['bone_b']}: {r['over_edges']}")
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
