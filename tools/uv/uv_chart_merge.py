# -*- coding: utf-8 -*-
"""uv_chart_merge.py — 保持单射性的 UV 裁片合并原语（纯 numpy）。

设计：
- 只提供「候选生成」与「局部缝合」，合法性必须由 `uv_injectivity.audit_faces` 独立判定；
  本模块不做质量/语义门禁，也不写文件。
- 对齐：沿两 chart 共享 3D 边界链，对 B 的共享顶点 UV 到 A 的对应 UV 拟合 2D 相似变换
  （旋转+平移+可选统一缩放，det=+1，不反射）。
- 松弛：固定 B 的共享边界到 A 目标、其余边界保持刚体变换位置，内部节点用调和（Laplacian）
  插值解出，避免整片拉伸；随后把共享边界的 (3D顶点, UV角点) 统一为同一 VT id，
  使 `chart_groups_from_corners` 将两片识别为同一 UV 岛（剩余边界缝才真正闭合）。
- 失败自动返回 None；调用方保留原图集。
"""
import os as _os, sys as _sys
import collections
import numpy as np
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))


def similarity_from_pairs(src, dst):
    """2D 相似变换 src->dst（det=+1）。返回 dict(R2x2,t,scale,residual_rms) 或 None。"""
    s = np.asarray(src, float); d = np.asarray(dst, float)
    if s.shape != d.shape or len(s) < 2:
        return None
    mu_s = s.mean(0); mu_d = d.mean(0)
    a = s - mu_s; b = d - mu_d
    denom = float(np.sum(a * a))
    if denom < 1e-18:
        return None
    # 复表示：b ≈ c * a，c = sum(conj(a)*b)/sum|a|^2
    zs = a[:, 0] + 1j * a[:, 1]
    zd = b[:, 0] + 1j * b[:, 1]
    c = np.sum(np.conj(zs) * zd) / denom
    scale = float(abs(c))
    if scale < 1e-12:
        return None
    th = float(np.angle(c))
    cs, sn = np.cos(th), np.sin(th)
    R = np.array([[cs, -sn], [sn, cs]], float)
    t = mu_d - scale * (R @ mu_s)
    pred = (scale * (s @ R.T) + t)
    rms = float(np.sqrt(np.mean(np.sum((pred - d) ** 2, axis=1))))
    return dict(R=R, t=t, scale=scale, angle_deg=float(np.degrees(th)), residual_rms=rms)


def _chart_nodes(F, FT, faces):
    nodes = set()
    for fi in faces:
        for t in FT[fi]:
            nodes.add(int(t))
    return sorted(nodes)


def _chart_edges(F, FT, faces):
    """UV 节点无向边 → 面计数（同一面内复用 vt id 时也不重复计）。"""
    cnt = collections.Counter()
    adj = collections.defaultdict(set)
    for fi in faces:
        ft = [int(t) for t in FT[fi]]
        n = len(ft)
        for k in range(n):
            a, b = ft[k], ft[(k + 1) % n]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            cnt[key] += 1
            adj[a].add(b); adj[b].add(a)
    boundary = {a for (a, b), c in cnt.items() if c == 1} | {b for (a, b), c in cnt.items() if c == 1}
    return cnt, adj, boundary


def harmonic_deform(VT, F, FT, faces, fixed_uv, fix_other_boundary=True):
    """固定边界/指定节点，对内部节点求调和坐标。返回 {vt_id: uv} 或 None。"""
    nodes = _chart_nodes(F, FT, faces)
    if not nodes:
        return {}
    idx = {v: i for i, v in enumerate(nodes)}
    cnt, adj, boundary = _chart_edges(F, FT, faces)
    fixed = {}
    for v in nodes:
        if int(v) in fixed_uv:
            fixed[v] = np.asarray(fixed_uv[int(v)], float)
        elif fix_other_boundary and v in boundary:
            fixed[v] = np.asarray(VT[v], float)
    n = len(nodes)
    if len(fixed) == n:
        return {v: fixed[v].copy() for v in nodes}
    free = [v for v in nodes if v not in fixed]
    free_pos = {v: i for i, v in enumerate(free)}
    fi = [idx[v] for v in free]; bi = [idx[v] for v in nodes if v in fixed]
    L = np.zeros((n, n), float)
    for v in nodes:
        i = idx[v]
        for u in adj[v]:
            j = idx[u]
            if i == j:
                continue
            L[i, i] += 1.0; L[j, j] += 1.0; L[i, j] -= 1.0; L[j, i] -= 1.0
    # 注意：按每条无向边加一次即可；当前循环遍历邻接两次会加两倍，等价于缩放不影响解
    A = L[np.ix_(fi, fi)]
    B = L[np.ix_(fi, bi)] if bi else np.zeros((len(fi), 0))
    Xb = np.array([fixed[nodes[j]] for j in bi], float).reshape(len(bi), 2) if bi else np.zeros((0, 2))
    rhs = -B @ Xb if bi else np.zeros((len(fi), 2))
    try:
        Xf = np.linalg.solve(A + 1e-12 * np.eye(len(fi)), rhs)
    except np.linalg.LinAlgError:
        Xf = np.linalg.lstsq(A + 1e-10 * np.eye(len(fi)), rhs, rcond=None)[0]
    out = {}
    for v in nodes:
        out[v] = fixed[v].copy() if v in fixed else Xf[free_pos[v]].copy()
    return out


def _face_vt_for_vertex(F, FT, fi):
    """face → {顶点: VT id}（面内重复顶点只取首个）。"""
    f = [int(v) for v in F[fi]]; ft = [int(t) for t in FT[fi]]
    out = {}
    for v, t in zip(f, ft):
        if v not in out:
            out[v] = t
    return out


def find_shared_edges(F, facesA, facesB):
    """两 chart 之间共享的 3D 无向边及其各自面角 UV 节点（O(|A|+|B|)）。"""
    edgesB = collections.defaultdict(list)
    for fj in facesB:
        fj = int(fj)
        g = [int(x) for x in F[fj]]
        m = len(g)
        for q in range(m):
            a, b = g[q], g[(q + 1) % m]
            key = (a, b) if a < b else (b, a)
            if fj not in edgesB[key]:
                edgesB[key].append(fj)
    out = []
    seen = set()
    for fi in facesA:
        fi = int(fi)
        f = [int(v) for v in F[fi]]
        n = len(f)
        for k in range(n):
            u, v = f[k], f[(k + 1) % n]
            key = (u, v) if u < v else (v, u)
            if key in seen or key not in edgesB:
                continue
            seen.add(key)
            for fj in edgesB[key]:
                if fj != fi:
                    out.append(dict(edge=key, fa=fi, fb=fj))
                    break
    return out


def _shared_components(shared):
    adj = collections.defaultdict(set)
    for i, sh in enumerate(shared):
        a, b = sh['edge']; adj[a].add(i); adj[b].add(i)
    seen = set(); comps = []
    for i in range(len(shared)):
        if i in seen: continue
        stack = [i]; seen.add(i); ids = []
        while stack:
            j = stack.pop(); ids.append(j)
            for v in shared[j]['edge']:
                for k in adj[v]:
                    if k not in seen:
                        seen.add(k); stack.append(k)
        comps.append(ids)
    comps.sort(key=lambda ids: (-len(ids), min(ids)))
    return comps


def _edge_direction(F, fi, edge):
    """返回面 fi 沿 edge 的遍历方向 +1（u->v）或 -1（v->u）。"""
    u, v = edge
    f = [int(x) for x in F[int(fi)]]
    m = len(f)
    for k in range(m):
        a, b = f[k], f[(k + 1) % m]
        if (a, b) == (u, v):
            return 1
        if (a, b) == (v, u):
            return -1
    return 0


def stitch_pair_diag(V, VT, F, FT, facesA, facesB, allow_scale=True, fix_other_boundary=True):
    """stitch_pair 的可诊断版本：返回 (cand_or_None, diag)。

    diag 至少含 reason（结构化退出路径）、以及各阶段可统计字段：
      invalid_input / no_shared_edges / corner_missing / boundary_corner_inconsistent /
      insufficient_boundary_chain / similarity_failed / harmonic_failed / ok。
    这里只诊断“候选生成”退出路径；畸变/合法性/质量门在 uv_merge_engine.evaluate_pair。
    """
    diag = dict(reason='ok', shared_edges=0, chain_edges=0, skipped_corner_missing=0,
                skipped_corner_inconsistent=0, same_direction_edges=0, shared_components=0,
                components_dropped=0, allow_scale=bool(allow_scale), detail={})
    facesA = [int(x) for x in facesA]; facesB = [int(x) for x in facesB]
    if not facesA or not facesB or set(facesA) & set(facesB):
        diag.update(reason='invalid_input', detail=dict(nA=len(facesA), nB=len(facesB),
                                                       overlap_faces=len(set(facesA) & set(facesB))))
        return None, diag
    shared = find_shared_edges(F, facesA, facesB)
    diag['shared_edges'] = len(shared)
    if not shared:
        diag['reason'] = 'no_shared_edges'
        return None, diag
    comps = _shared_components(shared)
    diag['shared_components'] = len(comps)
    ids = comps[0]
    diag['chain_edges'] = len(ids)
    diag['components_dropped'] = len(shared) - len(ids)
    chain = [shared[i] for i in ids]
    # 记录共享边在 A/B 面中的遍历方向（只做诊断，不在此增设绕序门）
    for sh in chain:
        da = _edge_direction(F, sh['fa'], sh['edge']); db = _edge_direction(F, sh['fb'], sh['edge'])
        if da != 0 and db != 0 and da == db:
            diag['same_direction_edges'] += 1
    # 逐共享边收集端点角点；要求同一 3D 顶点在 A/B 边界链内各自角点一致
    vtA = {}; vtB = {}
    edge_info = []
    for sh in chain:
        fa, fb = sh['fa'], sh['fb']; u, v = sh['edge']
        ma = _face_vt_for_vertex(F, FT, fa); mb = _face_vt_for_vertex(F, FT, fb)
        if u not in ma or v not in ma or u not in mb or v not in mb:
            diag['skipped_corner_missing'] += 1
            continue
        ok = True
        for x in (u, v):
            if x in vtA and vtA[x] != ma[x]: ok = False
            if x in vtB and vtB[x] != mb[x]: ok = False
        if not ok:
            diag['skipped_corner_inconsistent'] += 1
            continue
        vtA[u], vtA[v] = ma[u], ma[v]; vtB[u], vtB[v] = mb[u], mb[v]
        edge_info.append(dict(fa=fa, fb=fb, u=u, v=v))
    if len(edge_info) < 1 or len(vtA) < 2:
        if diag['skipped_corner_missing'] or diag['skipped_corner_inconsistent']:
            diag['reason'] = ('boundary_corner_inconsistent'
                              if diag['skipped_corner_inconsistent'] else 'corner_missing')
        else:
            diag['reason'] = 'insufficient_boundary_chain'
        diag['detail'].update(edge_info=len(edge_info), boundary_vertices=len(vtA))
        return None, diag
    verts = sorted(vtA.keys())
    src = np.array([VT[vtB[v]] for v in verts], float)
    dst = np.array([VT[vtA[v]] for v in verts], float)
    sim = similarity_from_pairs(src, dst)
    if sim is None:
        diag.update(reason='similarity_failed', detail=dict(boundary_vertices=len(verts)))
        return None, diag
    if not allow_scale:
        # 禁用缩放：只用旋转+平移，由单位尺度最小二乘求旋转（复用相似拟合角度/平移近似）
        R = sim['R']; mu_s = src.mean(0); mu_d = dst.mean(0)
        t = mu_d - R @ mu_s
        sim = dict(R=R, t=t, scale=1.0, angle_deg=sim['angle_deg'],
                   residual_rms=float(np.sqrt(np.mean(np.sum((src @ R.T + t - dst) ** 2, axis=1)))))
    # VT 副本（可能新增节点）；整块 ndarray 复制，避免每个 VT 建一个 Python 对象
    vt_arr = np.asarray(VT, float)
    vt_new = vt_arr.copy()
    # 变换 B 全部节点
    nodesB = _chart_nodes(F, FT, facesB)
    for t in nodesB:
        vt_new[t] = sim['scale'] * (sim['R'] @ vt_arr[t]) + sim['t']
    # 局部调和：B 共享边界到 A 目标，其余边界固定于刚体变换后位置
    fixed_uv = {vtB[v]: np.asarray(vt_arr[vtA[v]], float) for v in verts}
    node_pos = harmonic_deform(vt_new, F, FT, facesB, fixed_uv, fix_other_boundary=fix_other_boundary)
    if node_pos is None or any(not np.all(np.isfinite(p)) for p in node_pos.values()):
        diag['reason'] = 'harmonic_failed'
        return None, diag
    for t, p in node_pos.items():
        vt_new[t] = np.asarray(p, float)
    # 统一共享边界 corner 为同一新 VT id（每个共享 3D 顶点一个；更新 A/B 对应旧角点的所有面）
    # 仅复制 A/B 的面行（其他 chart 行只读共享），避免每个候选复制全图 5 万行 FT。
    ft_new = list(FT)
    changed_faces = set(facesA) | set(facesB)
    for fi in changed_faces:
        ft_new[fi] = list(FT[fi])
    new_vt_id = {}
    extra_uv = []
    for v in verts:
        uv = np.asarray(vt_arr[vtA[v]], float)
        vid = len(vt_new) + len(extra_uv); extra_uv.append(uv.copy()); new_vt_id[v] = vid
        for fi in facesA:
            f = [int(x) for x in F[fi]]
            for k, x in enumerate(f):
                if x == v and int(ft_new[fi][k]) == vtA[v]:
                    ft_new[fi][k] = vid
        for fi in facesB:
            f = [int(x) for x in F[fi]]
            for k, x in enumerate(f):
                if x == v and int(ft_new[fi][k]) == vtB[v]:
                    ft_new[fi][k] = vid
    if extra_uv:
        vt_new = np.vstack([vt_new, np.asarray(extra_uv, float)])
    diag['detail'].update(boundary_vertices=len(verts), edge_info=len(edge_info),
                          scale_ratio=float(sim['scale']), residual_rms=float(sim['residual_rms']))
    return dict(VT=vt_new, FT=ft_new,
                faces=sorted(set(facesA) | set(facesB)), facesA=facesA, facesB=facesB,
                sim=sim, shared_edges=len(edge_info), boundary_vertices=len(verts),
                new_vt_ids=new_vt_id, chain_edges=edge_info,
                shared_components=len(comps), components_dropped=len(shared) - len(ids),
                same_direction_edges=diag['same_direction_edges']), diag


def stitch_pair(V, VT, F, FT, facesA, facesB, allow_scale=True, fix_other_boundary=True):
    """生成两 chart 沿共享边界链缝合的候选（不修改输入）。返回候选 dict 或 None。"""
    cand, _ = stitch_pair_diag(V, VT, F, FT, facesA, facesB, allow_scale=allow_scale,
                               fix_other_boundary=fix_other_boundary)
    return cand
