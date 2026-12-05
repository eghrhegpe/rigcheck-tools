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
import re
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
            kv.get("out"), "quiet" in kv, "pure-weights" in kv, "via-controls" in kv)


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


def control_chain(arm, bone_name, depth=4):
    """沿 Copy Transforms 的 subtarget 上溯，找「真正能摆动的控制骨」。

    Rigify 结构里 DEF 骨被 tweak 骨接管，tweak 又被 MCH/控制骨接管；直接写 DEF 骨的
    rotation_euler 会被约束覆盖（2026-12-05 实测：丛雨 25 根 DEF 骨全 blocked）。
    这里只做一件事：把「谁驱动我」这条链拉出来，交给调用方逐个试摆，
    谁能真的让目标骨移动就用谁——不猜命名，不写死 rigify 规则。
    """
    chain, name, seen = [], bone_name, {bone_name}
    for _ in range(depth):
        pb = arm.pose.bones.get(name)
        if pb is None:
            break
        nxt = None
        for c in pb.constraints:
            if c.type == "COPY_TRANSFORMS" and getattr(c, "subtarget", ""):
                nxt = c.subtarget
                break
        if not nxt or nxt in seen:
            break
        chain.append(nxt)
        seen.add(nxt)
        name = nxt
    return chain


def main():
    bone_name, axis, deg, top, out, quiet, pure, via = args()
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
    # 摆不动的骨必须当场判死（R45-F1，2026-12-05 实测）：
    # 小春 obj-8K 重绑件的 DEF-spine 挂着 Copy Transforms + Stretch To（Rigify 结构，
    # 控制骨驱动 DEF 骨），写 rotation_euler 会被约束当场覆盖 ⇒ 网格一动不动，
    # 本脚本照旧打印 `>gate=0 (0.00%)`——一个**假全绿**。GLB 口径同一根骨真撕 298mm。
    # 这与 probe_deform.pose_moved 同一类防护：分不清「摆不动」和「摆动了没超线」时，
    # 读数会伪装成通过，所以宁可不给数。
    if pure:
        # 权重口径：把整条骨架的约束静音，只让「骨 × 权重」生效（对齐 GLB 的烘焙后状态）。
        # 为什么需要：Rigify 结构的 DEF 骨被控制骨 Copy Transforms 接管，直接写
        # rotation_euler 摆不动（2026-12-05 实测：丛雨 25 根 DEF 骨全 blocked）。
        # 静音后量的是**权重本身**能撕多大，不等于交付姿态读数——所以横幅必须喊出来。
        n_mute = 0
        for p2 in arm.pose.bones:
            for c in p2.constraints:
                if not c.mute:
                    c.mute = True
                    n_mute += 1
        bpy.context.view_layer.update()
        if not quiet:
            print(f"CONSTRAINTS_MUTED 静音 {n_mute} 条约束：读数=权重口径（非交付姿态，跨文件不可直接比）")
        doc["pure_weights"] = True
        doc["constraints_muted"] = n_mute
    e = [0.0, 0.0, 0.0]
    e["XYZ".index(axis)] = np.deg2rad(deg)
    posed_via = bone_name
    if via and not pure:
        # 控制骨口径：沿 Copy Transforms 链逐个试摆，以「目标 DEF 骨真的动了」为准。
        # 与 --pure-weights 的区别：约束还活着（Stretch To 的拉伸也在），读数更接近交付姿态，
        # 但摆动的是控制骨，轴是**控制骨**的轴，不能和 DEF 骨轴的读数混着比。
        # 控骨命名（Rigify 惯例）：DEF-upper_arm.L → upper_arm_fk.L；DEF-spine.001 → spine_fk.001
        base = bone_name
        for pre in ("DEF-", "ORG-", "MCH-"):
            if base.startswith(pre):
                base = base[len(pre):]
                break
        # 命名映射要认三种尾巴：`.L/.R`（upper_arm.L → upper_arm_fk.L）、
        # 三位序号（spine.001 → spine_fk.001）、无尾巴（spine → spine_fk）。
        # 早期只处理「序号」一种，导致小春那套无 DEF- 前缀的骨架 67 根骨全判不可摆。
        m = re.match(r"^(.*?)(\.(?:L|R|\d{3}))?$", base)
        stem, tail = (m.group(1), m.group(2) or "") if m else (base, "")
        cands = [stem + "_fk" + tail]
        if tail and tail not in (".L", ".R"):
            cands.append(stem + "_fk")
        cands = [c for c in cands if c in arm.pose.bones] + control_chain(arm, bone_name) + [bone_name]
        seen = []
        for c in cands:
            if c not in seen:
                seen.append(c)
        cands = seen
        # Rigify 的 IK_FK 开关：0=IK（FK 控制骨被断开，摆它整套不动），1=FK。
        # 今天在盘的 8 件都是 0.0（实测丛雨），所以「摆 FK 没反应」不是坏骨，是模式不对。
        switched = []
        for p3 in arm.pose.bones:
            if "IK_FK" in p3 and abs(float(p3["IK_FK"])) < 0.5:
                p3["IK_FK"] = 1.0
                switched.append(p3.name)
        if switched:
            bpy.context.view_layer.update()
            if not quiet:
                print(f"IK_FK→1.0（{len(switched)} 个开关）：切到 FK 模式再摆控制骨")
            doc["ik_fk_switched"] = switched
        hit = None
        for cand in cands:
            cpb = arm.pose.bones.get(cand)
            if cpb is None:
                continue
            clear_pose(arm)
            bpy.context.view_layer.update()
            base_mat = np.array(pb.matrix, dtype=np.float64).copy()
            cpb.rotation_euler = e
            bpy.context.view_layer.update()
            if float(np.abs(np.array(pb.matrix, dtype=np.float64) - base_mat).max()) > 1e-5:
                hit = cand
                break
        if hit is None:
            print(f"NO_CONTROL_MOVES {bone_name}：上溯 {len(cands) - 1} 根控制骨都摆不动")
            return 3
        posed_via = hit
        doc["posed_via"] = hit
        doc["control_chain"] = cands[:-1]
        if not quiet:
            print(f"POSED_VIA {hit}（驱动 {bone_name}；链 { ' → '.join(cands) }）")
        clear_pose(arm)
        bpy.context.view_layer.update()
        arm.pose.bones[hit].rotation_euler = e
        bpy.context.view_layer.update()
        dg.update()
        rest_mat = base_mat
    else:
        rest_mat = np.array(pb.matrix, dtype=np.float64).copy()
        pb.rotation_euler = e
        bpy.context.view_layer.update()
        dg.update()
    moved = float(np.abs(np.array(pb.matrix, dtype=np.float64) - rest_mat).max())
    if moved < 1e-5:
        cons = ", ".join(f"{c.name}({c.type})" for c in pb.constraints) or "无约束"
        doc.update({"blocked_by_constraints": True, "bone_matrix_delta": 0.0,
                    "constraints": [c.type for c in pb.constraints]})
        print(f"BONE_BLOCKED {bone_name} {axis}{deg:+g}°：姿态被约束接管（{cons}），骨未移动")
        print("摆不动 ≠ 没超线；本姿态读数作废（对照 probe_deform 的 blocked 口径）")
        if out:
            Path(out).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print("BLOCKED_BY_CONSTRAINTS")
        return 3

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
