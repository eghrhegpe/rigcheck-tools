# -*- coding: utf-8 -*-
"""core/weight_shell_envelope.py — 壳分类包络权重后端（公共候选后端，非默认）。

来源：莲-休闲裙 v2 原版多壳网格实验 A。Blender heat 在未焊多壳/多层服装上会整件
HEAT_EMPTY；该后端按“连通壳类别 + 骨架距离包络 + 邻接平滑 + 重合点一致化 + top-k 归一”
生成确定性权重，不依赖热扩散。它解决的是“多壳生成件没有可用权重后端”的问题，
不承诺蒙皮质量达标，动态质量仍需拉伸/接缝/穿插验收。

设计成纯函数 solve_shell_envelope(co, edges, bones) + Blender 适配 apply_shell_envelope，
便于接入共享绑定架构（weight_rebind / bindchain）作为独立后端候选；不改变默认距离后端。
"""
from __future__ import annotations
import numpy as np

SHELL_ENVELOPE_VERSION = 2
SHELL_ENVELOPE_SOURCE = "shell_envelope"


def _smoothstep(v, a, b):
    t = np.clip((v - a) / max(1e-9, (b - a)), 0, 1)
    return t * t * (3 - 2 * t)


def _components(n, edges):
    """复用并查集唯一实现 `core.topo.components`，不在这里另写 find/union。"""
    from core.topo import components as _topo_components
    labels, _sizes = _topo_components(n, edges)
    return np.asarray(labels, dtype=np.int64)


def classify_shells(co, edges, cx, zmin, H):
    """壳四类：0 default / 1 head_hair / 2 arm_accessory / 3 lower_skirt。"""
    roots = _components(len(co), edges)
    shell_cls = {}
    for ru in np.unique(roots):
        p = co[roots == ru]
        xmax = float(np.max(np.abs(p[:, 0] - cx)))
        zmax_s = float(p[:, 2].max() - zmin)
        zmin_s = float(p[:, 2].min() - zmin)
        xspan = float(p[:, 0].max() - p[:, 0].min())
        zspan = float(p[:, 2].max() - p[:, 2].min())
        cenx = abs(float(p[:, 0].mean() - cx))
        # 头/发壳必须同时“起点在上半身”；只看 zmax 到顶会把莲 v3 这种腰到顶的主壳
        # 误判成 head_hair，进而屏蔽手臂骨权重，导致袖子不跟手臂、手壳飞走。
        if (zmax_s > 0.83 * H and zmin_s > 0.52 * H) or (xmax < 0.09 * H and zmin_s > 0.60 * H):
            cls = 1
        elif cenx > 0.16 * H and zmin_s > 0.62 * H and zmax_s < 0.83 * H:
            cls = 2
        elif zmin_s > 0.48 * H and zspan > 0.45 * xspan and xmax < 0.25 * H:
            cls = 1
        elif zmax_s < 0.60 * H:
            cls = 3
        elif zmax_s < 0.70 * H and zmin_s < 0.42 * H and xmax > 0.15 * H:
            cls = 3
        else:
            cls = 0
        shell_cls[int(ru)] = cls
    vcls = np.array([shell_cls[int(r)] for r in roots], dtype=np.int8)
    return roots, vcls


def envelope_frame(co):
    """World-space character origin/height shared by all mesh parts."""
    co = np.asarray(co, dtype=np.float64)
    lower, upper = co.min(axis=0), co.max(axis=0)
    return (float(lower[2]), max(float(upper[2] - lower[2]), 1e-6),
            float((lower[0] + upper[0]) / 2), float(np.median(co[:, 1])))


def solve_shell_envelope(co, edges, bones, *, smooth_iters=8, max_inf=4, top_pre=8,
                         frame=None):
    """返回 (W, stats)。

    co: (N,3) 世界系坐标（Z 向上、X 左右、Y 前后）
    edges: (E,2) 网格边索引
    bones: [(name, head(3), tail(3))] 变形骨
    frame: envelope_frame(整份资产的点)；共享坐标尺，不跨件扩散/焊接。
    W: (N, n_bones) float32，已 top_inf 归一（默认 4 影响），权重和 1（零权重行除外）。
    """
    co = np.asarray(co, dtype=np.float64)
    edges = np.asarray(edges, dtype=np.int64)
    n = len(co)
    zmin, H, cx, cy = envelope_frame(co) if frame is None else frame
    roots, vcls = classify_shells(co, edges, cx, zmin, H)

    # 软组织掩码（相对身高归一，避免宽裙与手高耦合）
    ax = np.abs(co[:, 0] - cx)
    zz = co[:, 2] - zmin
    yy = np.abs(co[:, 1] - cy)
    arm_soft = (_smoothstep(ax, 0.035 * H, 0.085 * H)
                * _smoothstep(zz, 0.60 * H, 0.67 * H)
                * (1.0 - _smoothstep(yy, 0.07 * H, 0.12 * H))
                * (1.0 - _smoothstep(zz, 0.79 * H, 0.84 * H)))
    shoulder_soft = _smoothstep(ax, 0.025 * H, 0.065 * H) * _smoothstep(zz, 0.62 * H, 0.68 * H)
    leg_soft = (1.0 - _smoothstep(zz, 0.54 * H, 0.63 * H))

    B = [(str(nm), np.asarray(h, dtype=float), np.asarray(t, dtype=float))
         for nm, h, t in bones]
    D = np.zeros((n, len(B)), np.float32)
    for j, (nm, h, t) in enumerate(B):
        ab = t - h
        L2 = float(ab @ ab)
        if L2 < 1e-12:
            d = np.linalg.norm(co - h, axis=1)
        else:
            tt = np.clip(((co - h) @ ab) / L2, 0, 1)
            proj = h + tt[:, None] * ab
            d = np.linalg.norm(co - proj, axis=1)
        D[:, j] = d
    W = (1.0 / (D * D + (0.012 * H) ** 2)).astype(np.float32)
    c = [vcls == k for k in range(4)]
    for j, (nm, h, t) in enumerate(B):
        low = nm.lower()
        is_arm = any(k in low for k in ("upper_arm", "forearm", "hand"))
        is_sh = "shoulder" in low
        is_leg = any(k in low for k in ("thigh", "shin", "foot", "toe"))
        is_pel = "pelvis" in low
        mask = np.ones(n, dtype=np.float32)
        if "breast" in low:
            mask[:] = 0
        if is_arm:
            mask[c[1] | c[3]] = 0
            mask[c[0]] *= arm_soft[c[0]]
        if is_leg:
            mask[c[1] | c[2]] = 0
            mask[c[0]] *= leg_soft[c[0]]
        if is_sh:
            mask[c[1] | c[3]] = 0
            mask[c[0]] *= shoulder_soft[c[0]]
        if is_pel:
            mask[c[2]] = 0
        side = low.rsplit(".", 1)[-1] if "." in low else ""
        if (is_arm or is_sh or is_leg or is_pel) and side == "l":
            mask *= _smoothstep(co[:, 0] - cx, -0.02 * H, 0.03 * H)
        if (is_arm or is_sh or is_leg or is_pel) and side == "r":
            mask *= _smoothstep(-(co[:, 0] - cx), -0.02 * H, 0.03 * H)
        W[:, j] *= mask

    if W.shape[1] > top_pre:
        idx = np.argpartition(-W, top_pre, axis=1)[:, top_pre:]
        np.put_along_axis(W, idx, 0.0, axis=1)
    s = W.sum(1, keepdims=True)
    W = np.where(s > 0, W / np.maximum(s, 1e-9), 0.0).astype(np.float32)

    # 邻接平滑（8 轮 0.4 self + 0.6 neighbor avg）
    for _ in range(int(smooth_iters)):
        acc = np.zeros_like(W)
        cnt = np.zeros(n, np.float32)
        np.add.at(acc, edges[:, 0], W[edges[:, 1]])
        np.add.at(acc, edges[:, 1], W[edges[:, 0]])
        np.add.at(cnt, edges[:, 0], 1)
        np.add.at(cnt, edges[:, 1], 1)
        W = 0.4 * W + 0.6 * np.where(cnt[:, None] > 0, acc / np.maximum(cnt[:, None], 1), W)
        W = W.astype(np.float32)

    # 重合点（<=0.1mm）同壳类权重一致，避免 UV/OBJ 接缝在形变时裂开
    q = np.round(co / 1e-4).astype(np.int64)
    qkey = np.concatenate([q, vcls.astype(np.int64)[:, None]], axis=1)
    uq, invq = np.unique(qkey, axis=0, return_inverse=True)
    G = np.zeros((len(uq), W.shape[1]), np.float32)
    np.add.at(G, invq, W)
    XC = np.zeros(len(uq), np.float32)
    np.add.at(XC, invq, 1.0)
    W = (G / np.maximum(XC[:, None], 1.0))[invq].astype(np.float32)

    if max_inf and W.shape[1] > max_inf:
        idx = np.argpartition(-W, max_inf, axis=1)[:, max_inf:]
        np.put_along_axis(W, idx, 0.0, axis=1)
    s = W.sum(1, keepdims=True)
    W = np.where(s > 0, W / np.maximum(s, 1e-9), 0.0).astype(np.float32)

    weighted = W.sum(1) > 1e-6
    u, ccounts = np.unique(roots, return_counts=True)
    big_u = [int(u[i]) for i in np.argsort(-ccounts) if ccounts[i] >= 200]
    weighted_big = float(np.mean([weighted[roots == ru].mean() for ru in big_u])) if big_u else 0.0

    def region(name, mask):
        m = mask & weighted
        return dict(name=name, n=int(mask.sum()),
                    weighted_frac=round(float(m.sum() / max(1, int(mask.sum()))), 4),
                    mean_influences=round(float((W[mask] > 0.01).sum(1).mean()), 2) if mask.any() else None)

    regions = [
        region("wrist", (np.abs(co[:, 0] - cx) > 0.22 * H) & (co[:, 2] > 0.65 * H + zmin)
               & (co[:, 2] < 0.80 * H + zmin) & (np.abs(co[:, 1] - cy) < 0.07 * H)),
        region("knee", (co[:, 2] > 0.22 * H + zmin) & (co[:, 2] < 0.30 * H + zmin)
               & (np.abs(co[:, 0] - cx) > 0.02 * H)),
        region("shoulder_sleeve", (np.abs(co[:, 0] - cx) > 0.06 * H) & (np.abs(co[:, 0] - cx) < 0.24 * H)
               & (co[:, 2] > 0.66 * H + zmin) & (co[:, 2] < 0.80 * H + zmin)),
        region("skirt", (co[:, 2] > 0.24 * H + zmin) & (co[:, 2] < 0.56 * H + zmin)),
        region("ankle", (co[:, 2] < 0.10 * H + zmin)),
    ]
    stats = dict(
        backend=SHELL_ENVELOPE_SOURCE, version=SHELL_ENVELOPE_VERSION,
        height=round(H, 4), verts=int(n), skeleton_bones=len(B),
        shell_classes={k: int((vcls == j).sum()) for j, k in enumerate(("default", "head_hair", "arm_accessory", "lower_skirt"))},
        envelope=dict(weighted_frac=round(float(weighted.mean()), 4), n_shells_raw=int(len(u)),
                      n_big_shells=len(big_u), big_shell_weighted_frac=round(weighted_big, 4),
                      max_influences=int((W > 0.01).sum(1).max()),
                      mean_influences=round(float((W > 0.01).sum(1).mean()), 2), regions=regions),
        bones=[dict(name=nm, wsum=round(float(W[:, j].sum()), 1), wmax=round(float(W[:, j].max()), 4),
                    nverts=int((W[:, j] > 1e-5).sum())) for j, (nm, _h, _t) in enumerate(B)],
    )
    return W, stats


def apply_shell_envelope(rig, ob, *, smooth_iters=8, max_inf=4, stamp_source=True,
                         frame=None):
    """把 solve_shell_envelope 结果写到 ob（vertex groups + Armature modifier），返回 stats。"""
    import bpy
    me = ob.data
    co = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices], dtype=float)
    edges = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
    mw = rig.matrix_world
    bones = [(b.name, np.array((mw @ b.head_local)[:], dtype=float),
              np.array((mw @ b.tail_local)[:], dtype=float))
             for b in rig.data.bones if b.use_deform]
    W, stats = solve_shell_envelope(co, edges, bones, smooth_iters=smooth_iters,
                                     max_inf=max_inf, frame=frame)
    for vg in list(ob.vertex_groups):
        ob.vertex_groups.remove(vg)
    for j, (nm, _h, _t) in enumerate(bones):
        vg = ob.vertex_groups.new(name=nm)
        nz = np.nonzero(W[:, j] > 1e-5)[0]
        for i in nz:
            vg.add([int(i)], float(W[i, j]), "REPLACE")
    for m in list(ob.modifiers):
        if m.type == "ARMATURE":
            ob.modifiers.remove(m)
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig
    ob.parent = rig
    ob.matrix_parent_inverse = rig.matrix_world.inverted()
    if stamp_source:
        try:
            rig["rigcheck_weights_source"] = SHELL_ENVELOPE_SOURCE
        except Exception:
            pass
    return stats
