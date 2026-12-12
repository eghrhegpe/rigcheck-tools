# -*- coding: utf-8 -*-
"""deform_edge_forensics.py — 形变超线边的「哪条边、为什么」归因探针（纯 Python / numpy）

    python deform_edge_forensics.py <件.glb> [--top 30] [--deg 45] [--bone 子串] [--out r.json]

probe_deform 只回答「超线多少」，本探针回答「撕的是哪条边」：
对每根骨 × 每轴 ±deg 单转，用 CPU 线性混合蒙皮（LBS）算边长绝对增量，
把最坏的 N 条边连同**两端顶点、各自权重、所属连通壳**一起导出。

判据与 probe_deform 同口径：gate = max(绝对毫米, 身高 × 0.9%)；只报事实，不改权重、不写 asset.json。
与 Blender 探针的分工：无 Blender 也能跑（GLB 直读），读数是 GLB 侧口径（AGENTS「交付只认 GLB」）。

hypothesis（docs/759 后续）：超线主因是**壳间权重不连续**——相邻顶点一个吃 100% 脊柱、
一个吃 0%，转 45° 位移差几十毫米。输出里的 `cross_shell` / `weight_gap` 就是验这条：
top 边里跨壳占比高、且两端主导骨不同 ⇒ 假设成立；否则看 `same_shell` 里的边，指向权重算法本身。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter

import numpy as np
from rigcheck_util import ensure_utf8_stdio, GATE_HEIGHT_RATIO

ensure_utf8_stdio()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from glb import glb_gate as _gg    # 容器 + accessor 唯一实现（glbchunk）

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}


def _quat_mat(q):
    """glTF 四元数 [x,y,z,w] → 4×4（列主序语义，返回行主序便于 numpy @）。"""
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    m = np.eye(4, dtype=np.float64)
    m[:3, :3] = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])
    return m


def local_matrix(node):
    """glTF node → 4×4 局部矩阵（matrix 或 T·R·S）。"""
    if "matrix" in node:
        # glTF matrix 是列主序
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4, dtype=np.float64)
    if "scale" in node:
        m = np.diag(list(node["scale"]) + [1.0]) @ m
    if "rotation" in node:
        m = _quat_mat(node["rotation"]) @ m
    if "translation" in node:
        t = np.eye(4)
        t[:3, 3] = node["translation"]
        m = t @ m
    return m


def world_matrices(nodes, root=0):
    """按 children 拓扑算世界矩阵（父先于子；GLB 节点表通常是拓扑序，仍显式递归）。"""
    out = {}
    stack = [(root, np.eye(4))]
    while stack:
        i, parent_w = stack.pop()
        w = parent_w @ local_matrix(nodes[i])
        out[i] = w
        for c in nodes[i].get("children", []):
            stack.append((c, w))
    # 有些件有多根：补齐没走到的节点（各自当根）
    for i in range(len(nodes)):
        if i not in out:
            stack = [(i, np.eye(4))]
            while stack:
                k, pw = stack.pop()
                w = pw @ local_matrix(nodes[k])
                out[k] = w
                for c in nodes[k].get("children", []):
                    stack.append((c, w))
    return out


def rot_axis(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4)
    if axis == "X":
        m[1:3, 1:3] = [[c, -s], [s, c]]
    elif axis == "Y":
        m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    else:
        m[0:2, 0:2] = [[c, -s], [s, c]]
    return m


def shells_of(nv, edges):
    """连通壳 id（并查集）；返回 length-nv 的数组。"""
    par = np.arange(nv, dtype=np.int64)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for a, b in edges:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            par[ra] = rb
    roots = np.array([find(i) for i in range(nv)])
    _, ids = np.unique(roots, return_inverse=True)
    return ids


def load_skinned(path):
    """读带蒙皮的 GLB，合并**全部** mesh primitive（成品 GLB 常按材质拆成几十上百个 primitive）。

    每个 primitive 的顶点先乘自己所在节点的世界矩阵烘到场景空间，随后统一按 W_mesh=I 蒙皮
    （等价于 jointMatrix' = W_joint @ IBM @ W_mesh），这样多节点/多 primitive 也只有一个坐标系。
    """
    g, binc, _ = _gg.parse_glb(path)
    if not g.get("skins"):
        raise SystemExit("没有 skin：这不是绑定件（生成源 GLB 没有权重）")
    skin = g["skins"][0]
    nodes = g["nodes"]
    worlds = world_matrices(nodes)
    P, J, W, IDX, MESH = [], [], [], [], []
    base = 0
    for ni, node in enumerate(nodes):
        if node.get("mesh") is None:
            continue
        wm = worlds[ni]
        for prim in g["meshes"][node["mesh"]]["primitives"]:
            at = prim.get("attributes", {})
            if not {"POSITION", "JOINTS_0", "WEIGHTS_0"} <= set(at):
                continue
            pos = _gg.accessor_np(g, binc, at["POSITION"]).astype(np.float64)
            jnt = _gg.accessor_np(g, binc, at["JOINTS_0"]).astype(np.int64)
            wgt = _gg.accessor_np(g, binc, at["WEIGHTS_0"]).astype(np.float64)
            if jnt.ndim == 1:
                jnt = jnt.reshape(-1, 1)
            if wgt.ndim == 1:
                wgt = wgt.reshape(-1, 1)
            if jnt.shape[1] < 4:            # 补齐到 4 槽
                pad = 4 - jnt.shape[1]
                jnt = np.pad(jnt, ((0, 0), (0, pad)))
                wgt = np.pad(wgt, ((0, 0), (0, pad)))
            ph = np.concatenate([pos, np.ones((len(pos), 1))], axis=1)
            pos = (wm @ ph.T).T[:, :3]
            if prim.get("indices") is None:
                idx = np.arange(len(pos), dtype=np.int64)
            else:
                idx = _gg.accessor_np(g, binc, prim["indices"]).reshape(-1).astype(np.int64)
            if len(idx) % 3:
                idx = idx[: len(idx) // 3 * 3]
            P.append(pos); J.append(jnt); W.append(wgt); IDX.append(idx + base)
            base += len(pos)
            MESH.append(np.full(len(pos), len(MESH), dtype=np.int64))
    if not P:
        raise SystemExit("没有任何带权重的 primitive")
    pos = np.vstack(P); jnt = np.vstack(J); wgt = np.vstack(W)
    idx = np.concatenate(IDX)
    # 权重归一（个别导出件权重和≠1）
    ssum = wgt.sum(1, keepdims=True)
    ssum[ssum == 0] = 1.0
    wgt = wgt / ssum
    tri = idx.reshape(-1, 3)
    e = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    e.sort(axis=1)
    e = e[e[:, 0] != e[:, 1]]
    edges = np.unique(e, axis=0)
    ibm = _gg.accessor_np(g, binc, skin["inverseBindMatrices"]).astype(np.float64)
    ibm = np.array([m.reshape(4, 4).T for m in ibm])   # 列主序 → 行主序
    return dict(g=g, nodes=nodes, skin=skin, pos=pos, jnt=jnt, wgt=wgt,
                edges=edges, ibm=ibm, worlds=worlds, w_mesh=np.eye(4),
                prims=len(MESH))


def skin_positions(mesh, worlds_local, joint_nodes, ibm, w_mesh):
    """LBS：返回 (N,3) 世界空间位置。worlds_local 为当前姿态下所有节点世界矩阵。"""
    # jointMatrix = inv(W_mesh) @ W_joint @ IBM
    inv_mesh = np.linalg.inv(w_mesh)
    jm = np.array([inv_mesh @ worlds_local[j] @ ibm[k] for k, j in enumerate(joint_nodes)])
    # 每个顶点的 4 个影响
    p = mesh["pos"]
    out = np.zeros_like(p)
    for s in range(4):
        M = jm[mesh["jnt"][:, s]]                 # (N,4,4)
        w = mesh["wgt"][:, s][:, None]
        ph = np.concatenate([p, np.ones((len(p), 1))], axis=1)   # (N,4)
        q = np.einsum("nij,nj->ni", M, ph)[:, :3]
        out += w * q
    return out


def forensics(path, top=30, deg=45.0, bone_filter=None, max_poses=None, keep_rows=False):
    mesh = load_skinned(path)
    g, nodes, skin = mesh["g"], mesh["nodes"], mesh["skin"]
    joint_nodes = list(skin["joints"])
    names = [nodes[i].get("name") or f"node{i}" for i in joint_nodes]
    pos, jnt, wgt, edges = mesh["pos"], mesh["jnt"], mesh["wgt"], mesh["edges"]
    nv = len(pos)
    shells = shells_of(nv, edges)
    height_m = float(pos[:, 1].max() - pos[:, 1].min())
    gate_mm = max(1.0, height_m * 1000 * GATE_HEIGHT_RATIO)
    rest_len = np.linalg.norm(pos[edges[:, 0]] - pos[edges[:, 1]], axis=1) * 1000

    # 顶点 → 哪些 slot 影响；每个骨的受影响顶点/边（预计算，避免每姿态全量）
    aff_cache = {}
    for k in range(len(joint_nodes)):
        mask = np.zeros(nv, dtype=bool)
        for s in range(4):
            mask |= (jnt[:, s] == k) & (wgt[:, s] > 0)
        if mask.any():
            em = mask[edges[:, 0]] | mask[edges[:, 1]]
            aff_cache[k] = (np.where(mask)[0], np.where(em)[0])

    rows = []
    bad_verts = set()
    base_worlds = mesh["worlds"]
    base_pos = skin_positions(mesh, base_worlds, joint_nodes, mesh["ibm"], mesh["w_mesh"])
    rest_err = float(np.abs(base_pos - pos).max() * 1000)
    # 用蒙皮后的 rest 作基线（与姿态同口径，抵消 bind 误差）
    base_len = np.linalg.norm(base_pos[edges[:, 0]] - base_pos[edges[:, 1]], axis=1) * 1000

    poses = 0
    for k, name in enumerate(names):
        if bone_filter and bone_filter not in name:
            continue
        if k not in aff_cache:
            continue
        aff_v, aff_e = aff_cache[k]
        for axis in ("X", "Y", "Z"):
            for sign in (+1, -1):
                if max_poses and poses >= max_poses:
                    break
                # 旋转该关节的局部矩阵（骨骼本地系），重算全树世界矩阵
                local = {i: local_matrix(nodes[i]) for i in range(len(nodes))}
                local[joint_nodes[k]] = local[joint_nodes[k]] @ rot_axis(axis, sign * deg)
                worlds = _worlds_from_local(nodes, joint_nodes[k], local, base_worlds)
                posed = skin_positions(mesh, worlds, joint_nodes, mesh["ibm"], mesh["w_mesh"])
                # 父骨一转，**整条子链**都动；不能只把「有该骨权重的顶点」换掉——
                # 那样另一端留在 rest，会量出假撕裂（2026-12-05 首版实测：真 Δ=0 报成 202mm）。
                moved = posed
                d = np.abs(np.linalg.norm(moved[edges[:, 0]] - moved[edges[:, 1]], axis=1) * 1000 - base_len)
                e_ids = np.arange(len(edges))
                dd = d[e_ids]
                if dd.size == 0:
                    continue
                j = int(e_ids[int(np.argmax(dd))])
                a, b = int(edges[j, 0]), int(edges[j, 1])
                wa = _top_weights(jnt[a], wgt[a], names)
                wb = _top_weights(jnt[b], wgt[b], names)
                rows.append(dict(bone=name, axis=axis, deg=sign * deg,
                                 edge=int(j), delta_mm=float(dd.max()),
                                 rest_mm=float(rest_len[j]),
                                 posed_mm=float(np.linalg.norm(moved[edges[j, 0]] - moved[edges[j, 1]]) * 1000),
                                 v0=a, v1=b,
                                 shell0=int(shells[a]), shell1=int(shells[b]),
                                 cross_shell=bool(shells[a] != shells[b]),
                                 w0=wa, w1=wb, weight_gap=_gap(wa, wb),
                                 over=int((dd > gate_mm).sum())))
                for e in e_ids[dd > gate_mm]:
                    bad_verts.add(int(edges[e, 0])); bad_verts.add(int(edges[e, 1]))
                poses += 1

    rows.sort(key=lambda r: -r["delta_mm"])
    picked = [dict(r) for r in rows[:top]]
    for r in picked:
        r["p0"] = [round(float(x) * 1000, 1) for x in base_pos[r["v0"]]]
        r["p1"] = [round(float(x) * 1000, 1) for x in base_pos[r["v1"]]]
        r["over_gate"] = r["delta_mm"] / gate_mm
    # 全部姿态的 worst 边统计（不只 topN）——判断「少数杂散顶点」还是「成片硬缝」
    all_gap = [r["weight_gap"] for r in rows]
    verts = {r["v0"] for r in rows} | {r["v1"] for r in rows}
    pairs = Counter(tuple(sorted([(r["w0"] or [("?", 0)])[0][0], (r["w1"] or [("?", 0)])[0][0]])) for r in rows)
    summary = dict(
        file=_rel(path), verts=nv, edges=int(len(edges)), shells=int(shells.max()) + 1,
        joints=len(joint_nodes), height_m=round(height_m, 4), gate_mm=round(gate_mm, 2),
        poses=poses, rest_bind_err_mm=round(rest_err, 3),
        top_n=len(picked),
        cross_shell_share=round(sum(1 for r in rows if r["cross_shell"]) / max(1, len(rows)), 3),
        mean_weight_gap=round(float(np.mean(all_gap)) if all_gap else 0.0, 3),
        worst_gap_ge_090_share=round(sum(1 for g in all_gap if g > 0.9) / max(1, len(all_gap)), 3),
        distinct_worst_verts=len(verts),
        ever_over_verts=len(bad_verts),
        ever_over_share=round(len(bad_verts) / max(1, nv) * 100, 2),
        median_over_edges=float(np.median([r["over"] for r in rows])) if rows else 0,
        max_over_edges=int(max((r["over"] for r in rows), default=0)),
        worst_over_gate=round(picked[0]["delta_mm"] / gate_mm, 2) if picked else 0,
        worst_bone_pairs=pairs.most_common(6),
        top_bones=Counter(r["bone"] for r in rows if r["delta_mm"] > gate_mm).most_common(8),
    )
    return dict(summary=summary, edges=picked, all_rows=rows if keep_rows else len(rows))


def _worlds_from_local(nodes, changed, local, base_worlds):
    """只重算 changed 子树；其余沿用基准世界矩阵。"""
    out = dict(base_worlds)
    stack = [(changed, out.get(_parent_of(nodes, changed), np.eye(4)))]
    while stack:
        i, pw = stack.pop()
        w = pw @ local[i]
        out[i] = w
        for c in nodes[i].get("children", []):
            stack.append((c, w))
    return out


_PARENT = None


def _parent_of(nodes, idx):
    global _PARENT
    if _PARENT is None:
        _PARENT = {}
        for i, n in enumerate(nodes):
            for c in n.get("children", []):
                _PARENT[c] = i
    return _PARENT.get(idx, idx)


def _top_weights(j, w, names, n=3):
    order = np.argsort(-w)
    return [[names[int(j[i])], round(float(w[i]), 3)] for i in order[:n] if w[i] > 1e-6]


def _gap(wa, wb):
    """两端「主导骨集合」的权重差：1 - 共同骨权重和（1 = 完全不共享承重骨）。"""
    da, db = dict(wa), dict(wb)
    common = set(da) & set(db)
    return round(1.0 - sum(min(da[k], db[k]) for k in common), 3)


def _rel(p):
    try:
        return os.path.relpath(os.path.abspath(p), os.getcwd())
    except Exception:
        return p


def main(argv=None):
    ap = argparse.ArgumentParser(description="形变超线边归因（GLB 直读，无需 Blender）")
    ap.add_argument("glb")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--deg", type=float, default=45.0)
    ap.add_argument("--bone", default=None, help="只测名字含该子串的骨")
    ap.add_argument("--max-poses", type=int, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--rows", action="store_true", help="JSON 里保留全部姿态明细")
    a = ap.parse_args(argv)
    res = forensics(a.glb, top=a.top, deg=a.deg, bone_filter=a.bone,
                    max_poses=a.max_poses, keep_rows=a.rows)
    s = res["summary"]
    print(f"== {s['file']} ==")
    print(f"顶点 {s['verts']} / 边 {s['edges']} / 壳 {s['shells']} / 骨 {s['joints']} / "
          f"身高 {s['height_m']}m / gate {s['gate_mm']}mm / 姿态 {s['poses']} / bind误差 {s['rest_bind_err_mm']}mm")
    print(f"全部 {s['poses']} 姿态 worst 边：跨壳 {s['cross_shell_share']*100:.0f}% ｜ 权重缺口≥0.9 "
          f"{s['worst_gap_ge_090_share']*100:.0f}% ｜ 平均缺口 {s['mean_weight_gap']} ｜ "
          f"worst 顶点 {s['distinct_worst_verts']} 个 ｜ 最坏 {s['worst_over_gate']}× gate")
    print(f"超线规模：曾有边超线的顶点 {s['ever_over_verts']} 个（{s['ever_over_share']}%）｜ "
          f"每姿态超线边数 中位 {s['median_over_edges']:.0f} / 最多 {s['max_over_edges']}")
    print("高频骨对：" + " ｜ ".join(f"{a}/{b}×{n}" for (a, b), n in s["worst_bone_pairs"]))
    print(f"{'骨':22}{'轴':>3}{'度':>5}{'Δmm':>8}{'×gate':>7}{'rest':>7}{'跨壳':>5}{'权重缺口':>8}  两端主导骨")
    for r in res["edges"]:
        print(f"{r['bone'][:20]:22}{r['axis']:>3}{r['deg']:>5.0f}{r['delta_mm']:>8.1f}{r['over_gate']:>7.1f}"
              f"{r['rest_mm']:>7.1f}{'是' if r['cross_shell'] else '否':>5}{r['weight_gap']:>8.2f}  "
              f"{r['w0'][0][0] if r['w0'] else '-'} / {r['w1'][0][0] if r['w1'] else '-'}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print(f"\n写出 {a.out}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
