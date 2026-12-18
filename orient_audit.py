# -*- coding: utf-8 -*-
"""orient_audit.py — 面级朝向审计（3A）：把「翻转」从边级候选拆成四种面级结论

## 为什么另开一件

同一个 v3 白模，「翻转」有四个互不相等的数：**46**（翻转边：恰好 2 面、绕向相同）、
**76**（这些边涉及的多边形）、**11**（`topo_flow` 的另一套面级判据），而 `g1gate` 的
`PART_WARN` 里又写作「翻转 2 件」。四个数不能互相替代，也没人说得清哪个该进验收。

追下去发现更关键的事实：46 条翻转边到最近非流形顶点的距离 **46/46 ≤ 0.1 mm**。
它们不是 46 个倒置面，而是**非流形交汇点上的伴随读数**——那里「哪一面是参考」本身没有定义。
把这种数当缺陷计数，等于把「判不了」算成「判坏了」。

## 四分类（本工具的唯一输出口径）

    ORIENTED_VALID      与邻面绕向一致（相对可靠）
    INVERTED_FACE       与邻面绕向相反，且参考方向可靠 → 真倒置
    FLIP_AT_JUNCTION    与邻面相反，但**拓扑上**贴着非流形边/顶点 → 判不了，保留证据不计缺陷
    FLIP_UNRESOLVED     参考方向矛盾（传播冲突）或孤立面 → 判不了

另有 `shell_inside_out_count`：闭合壳整体里朝外（有向体积为负）——这是**全局**倒置，
与「个别面翻」是两种责任，单列不混算。

## 三条纪律（写死在这里，改判据先改这段）

1. **拓扑优先，距离只做记录**。判「交汇点」只看是否与非流形边/顶点拓扑相连；
   空间距离（`JUNCTION_EPS_MM`）只写进证据，不参与分类。否则两个贴着但毫无拓扑关系的
   面会被误判成「同一交汇点」，把真倒置洗掉。
2. **不用被检面自己的法向当参考**。参考方向来自：闭合壳的有向体积（全局符号）＋
   沿流形边的绕向传播（相对符号）。OBJ 里若有 `vn` 只作独立对照，缺失时不猜。
3. **四边形要按 Jacobian 采点判**，不能只看一个面法向：双线性取样 3×3，任一点
   det ≤ 0 即记 folded（蝴蝶结面就是这样抓出来的）。

## 用法

    python _rigcheck/orient_audit.py <x.obj> [--json out.json] [--evidence=8]

退出码只表达「跑通 / 跑不通」，不表达 pass/fail——它是审计，不是闸。
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict, deque

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

ORIENT_REV = 2
JUNCTION_EPS_MM = 0.1      # 仅记录用：交汇点候选与顶点的最近距离（不参与分类）

C_VALID = "ORIENTED_VALID"
C_INVERT = "INVERTED_FACE"
C_AT_JUNC = "FLIP_AT_JUNCTION"
C_UNRESOLVED = "FLIP_UNRESOLVED"
CLASSES = (C_VALID, C_INVERT, C_AT_JUNC, C_UNRESOLVED)
# 逐面码的唯一映射：`face_codes()` 的返回契约、`--faces-json` 落盘、融合层读码都走这张表。
CODE_OF_CLASS = {C_VALID: "V", C_INVERT: "I", C_AT_JUNC: "J", C_UNRESOLVED: "U"}
CLASS_OF_CODE = {v: k for k, v in CODE_OF_CLASS.items()}


def load_obj(path):
    """→ (V (N,3), F list[list[int]] 0-based, VN list[array|None] 每面顶点法向或 None)。"""
    V, F, FN = [], [], []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("v "):
                V.append([float(x) for x in ln.split()[1:4]])
            elif ln.startswith("f "):
                vs, ns = [], []
                for tok in ln.split()[1:]:
                    parts = tok.split("/")
                    vs.append(int(parts[0]) - 1)
                    ns.append(int(parts[2]) - 1 if len(parts) >= 3 and parts[2] else -1)
                F.append(vs)
                FN.append(ns)
    V = np.asarray(V, dtype=float) if V else np.zeros((0, 3))
    return V, F, FN


def build_edges(F):
    """边 → [(面号, 绕向 +1 表示按 min→max 走, -1 反之)]。"""
    edges = defaultdict(list)
    for fi, f in enumerate(F):
        n = len(f)
        for i in range(n):
            a, b = f[i], f[(i + 1) % n]
            if a == b:
                continue
            edges[(a, b) if a < b else (b, a)].append((fi, 1 if a < b else -1))
    return edges


def _components(nf, edges):
    """沿「恰好 2 面」的边求面连通分量。

    并查集不在这里自己写——`topology.union_find()` 是唯一实现（2026-12-14 收口），
    口径 `face`（共边才算同壳），与 `part_peek` / 体检 / 门禁一致。
    """
    from topology import union_find as _uf
    find, union = _uf(nf)
    for refs in edges.values():
        if len(refs) != 2:
            continue
        union(refs[0][0], refs[1][0])
    return [find(i) for i in range(nf)]


def _propagate(nf, edges, comp_of, skip=None):
    """沿流形边传播绕向 → flip[i] ∈ {0,1}，无法判定为 -1；返回冲突面集合。

    符号约定：一致相邻的两面对共享边必须**反向**遍历。若同向，说明必有一面翻——
    翻哪一面由传播种子决定，所以这里给的是**相对**结论（这正是「局部倒置」需要的）。
    """
    adj = defaultdict(list)
    for (a, b), refs in edges.items():
        if len(refs) != 2:
            continue
        if skip and (refs[0][0] in skip or refs[1][0] in skip):
            continue
        (f1, d1), (f2, d2) = refs
        adj[f1].append((f2, d1 != d2))
        adj[f2].append((f1, d1 != d2))

    deg = [0] * nf
    for f1, lst in adj.items():
        deg[f1] = len(lst)
    flip = [-1] * nf
    conflicts = set()
    by_comp = defaultdict(list)
    for i, c in enumerate(comp_of):
        by_comp[c].append(i)
    for c, faces in by_comp.items():
        flip[faces[0]] = 0
        q = deque([faces[0]])
        while q:
            f = q.popleft()
            for g, proper in adj[f]:
                want = flip[f] if proper else 1 - flip[f]
                if flip[g] == -1:
                    flip[g] = want
                    q.append(g)
                elif flip[g] != want:
                    conflicts.add(f)
                    conflicts.add(g)
    return flip, conflicts, deg


def _signed_volume(V, F, faces, flip=None):
    """闭合壳的有向体积（扇形三角化）。>0 视为朝外。

    `flip` 给定时按 flip 反向绕序——这是「应用传播结果之后」的体积，
    用来在多解里选正解：同一个连通集有两种自洽的绕向，只有一种让体积为正。
    """
    vol = 0.0
    for fi in faces:
        f = F[fi]
        idx = list(reversed(f)) if (flip and flip[fi] == 1) else f
        v0 = V[idx[0]]
        for k in range(1, len(idx) - 1):
            vol += float(np.dot(v0, np.cross(V[idx[k]], V[idx[k + 1]]))) / 6.0
    return vol


def _newell_normal(P):
    n = np.zeros(3)
    m = len(P)
    for i in range(m):
        a, b = P[i], P[(i + 1) % m]
        n += np.cross(a, b)
    return n


def quad_jacobian(P):
    """四边形双线性映射的 Jacobian：3×3 采样，返回最小 det（相对面法向，>0 才算正）。

    只看一个面法向不够：蝴蝶结面（对角交叉）的 Newell 法向可以近似为零，而四个角的
    Jacobian 有两个为负。采点判据把这种情况抓出来。
    """
    if len(P) != 4:
        return None
    n = _newell_normal(P)
    if float(np.linalg.norm(n)) < 1e-12:
        n = np.cross(P[1] - P[0], P[2] - P[0])
    ln = float(np.linalg.norm(n))
    if ln <= 0:
        return 0.0
    n = n / ln
    p0, p1, p2, p3 = P
    best = None
    for s in (0.08, 0.5, 0.92):
        for t in (0.08, 0.5, 0.92):
            ds = (1 - t) * (p1 - p0) + t * (p2 - p3)
            dt = (1 - s) * (p3 - p0) + s * (p2 - p1)
            det = float(np.dot(np.cross(ds, dt), n))
            best = det if best is None else min(best, det)
    return best


def audit(path, evidence=8, faces_out=False):
    """跑一遍面级朝向审计。返回 dict（可 JSON 序列化）。

    `faces_out=True` 追加 `face_codes`：逐面类别的单字符串（V/I/J/U），供交叉校验
    与人工目检定位——只给计数的话，任何独立复核都要重写一遍分类逻辑。
    """
    V, F, FN = load_obj(path)
    nf = len(F)
    r = {"file": path, "orient_rev": ORIENT_REV, "faces": nf, "verts": int(len(V))}
    if nf == 0:
        r.update(classes={c: 0 for c in CLASSES}, coverage_ratio=0.0)
        return r

    edges = build_edges(F)
    n_bnd = sum(1 for refs in edges.values() if len(refs) == 1)
    n_nm = sum(1 for refs in edges.values() if len(refs) > 2)
    r["boundary_edges"] = n_bnd
    r["nonmanifold_edges"] = n_nm

    # 拓扑上的「交汇点」：贴着 >2 面边的面 + 贴着非流形顶点的面（后者用顶点归属，不用距离）
    nm_verts = set()
    for (a, b), refs in edges.items():
        if len(refs) > 2:
            nm_verts.add(a)
            nm_verts.add(b)
    face_nm_edges = defaultdict(int)
    for (a, b), refs in edges.items():
        if len(refs) > 2:
            for fi, _ in refs:
                face_nm_edges[fi] += 1
    face_nm_vert = defaultdict(int)
    for fi, f in enumerate(F):
        for v in f:
            if v in nm_verts:
                face_nm_vert[fi] += 1

    comp_of = _components(nf, edges)
    flip, conflicts, deg = _propagate(nf, edges, comp_of)

    by_comp = defaultdict(list)
    for i, c in enumerate(comp_of):
        by_comp[c].append(i)

    # 规范化：传播只给**相对**结论（翻转集中在种子那一侧），两种自洽解里要选一种：
    #   闭合壳 → 让有向体积为正的那一种（唯一的物理正解）；
    #   开放片 → 多数票（少数面才算「翻」），恰好一半 → 判不了。
    bnd_faces = set()
    for refs in edges.values():
        if len(refs) == 1:
            bnd_faces.add(refs[0][0])
    nm_faces = set(face_nm_edges)
    inside_out = {}
    comp_closed = {}
    ambiguous = set()
    for c, faces in by_comp.items():
        # 闭合 = 无自由边 且 不碰非流形面。第二个条件**是用户的裁决**：交汇点上的
        # 面本来就「哪面是参考」不唯一（FLIP_AT_JUNCTION 的由来），让体积判据去给它们
        # 定全局朝向，会把交汇点候选改判成 INVERTED（T4 实测 5 面误转正）。
        # 代价是「闭合壳带鳍片 + 整壳反绕」这类会被降级成多数票（T13 记为已知缺口）。
        closed = not any(f in bnd_faces for f in faces) and not any(f in nm_faces for f in faces)
        comp_closed[c] = closed
        n_flip = sum(1 for f in faces if flip[f] == 1)
        if closed:
            if _signed_volume(V, F, faces, flip) < 0:
                for f in faces:
                    flip[f] = 1 - flip[f] if flip[f] != -1 else -1
                n_flip = sum(1 for f in faces if flip[f] == 1)
            # 「整壳里朝外」= 每一面都要翻才得到正体积。用 >半 会把「5 面反、1 面正」
            # 的壳报成整壳里朝外（6 面全红），把大块反绕和全局反向混为一谈（T9）。
            inside_out[c] = n_flip == len(faces)
        else:
            inside_out[c] = False
            if n_flip == len(faces) / 2 and len(faces) > 1:
                ambiguous.add(c)
            elif n_flip > len(faces) / 2:
                for f in faces:
                    flip[f] = 1 - flip[f] if flip[f] != -1 else -1

    cls = {}
    reason = {}
    for fi in range(nf):
        c = comp_of[fi]
        if fi in conflicts:
            cls[fi], reason[fi] = C_UNRESOLVED, "参考方向传播冲突"
        elif c in ambiguous:
            cls[fi], reason[fi] = C_UNRESOLVED, "开放片翻转与未翻各占一半，多数票无意义"
        elif flip[fi] == -1:
            cls[fi], reason[fi] = C_UNRESOLVED, "孤立面（无流形邻面）"
        elif deg[fi] == 0:
            # 种子自己永远是 flip=0，但「没有任何邻面可对照」时这个 0 不是证据
            cls[fi], reason[fi] = C_UNRESOLVED, "没有任何流形邻面可作参考"
        elif inside_out.get(c):
            cls[fi], reason[fi] = C_INVERT, "整个闭合壳里朝外（有向体积<0）"
        elif flip[fi] == 1:
            if face_nm_edges.get(fi) or face_nm_vert.get(fi):
                cls[fi], reason[fi] = C_AT_JUNC, "与非流形边/顶点拓扑相连，参考方向不唯一"
            else:
                cls[fi], reason[fi] = C_INVERT, "与邻面绕向相反"
        else:
            cls[fi], reason[fi] = C_VALID, ""

    counts = {c: 0 for c in CLASSES}
    for fi in range(nf):
        counts[cls[fi]] += 1
    r["classes"] = counts
    r["coverage_ratio"] = round((nf - counts[C_UNRESOLVED]) / nf, 6) if nf else 0.0
    r["reference_conflict_faces"] = len(conflicts)
    r["shell_inside_out_count"] = sum(1 for c, v in inside_out.items() if v)
    r["closed_components"] = sum(1 for v in comp_closed.values() if v)
    r["components"] = len(by_comp)
    # 倒置面是不是「连成一片」：整片反绕（一张发片/一层壳朝里）与散落的个别面是两种病。
    # 判据只用流形边相邻（拓扑），不用距离。
    inv_set = [fi for fi in range(nf) if cls[fi] == C_INVERT]
    inv_idx = {f: k for k, f in enumerate(inv_set)}
    from topology import union_find as _uf
    _fp, _union = _uf(len(inv_set))

    for (a, b), refs in edges.items():
        if len(refs) != 2:
            continue
        f1, f2 = refs[0][0], refs[1][0]
        if f1 in inv_idx and f2 in inv_idx:
            _union(inv_idx[f1], inv_idx[f2])
    patches = defaultdict(int)
    for f in inv_set:
        patches[_fp(inv_idx[f])] += 1
    sizes = sorted(patches.values(), reverse=True)
    r["inverted_patches"] = {"max": sizes[0] if sizes else 0,
                             "count": len(sizes),
                             "ge10": sum(1 for x in sizes if x >= 10)}

    # 逐件（连通分量）明细：倒置是「整件里朝外」还是「件内个别面翻」，责任完全不同
    comp_rows = []
    for c, faces in by_comp.items():
        inv = sum(1 for f in faces if cls[f] == C_INVERT)
        if inv or inside_out.get(c):
            comp_rows.append({"comp": int(c), "faces": len(faces), "inverted": inv,
                              "closed": bool(comp_closed[c]),
                              "inside_out": bool(inside_out.get(c))})
    comp_rows.sort(key=lambda x: -x["inverted"])
    r["components_with_inverted"] = comp_rows[:12]
    r["junction_touching_faces"] = len(nm_faces) + sum(
        1 for fi in face_nm_vert if fi not in nm_faces)

    # 四边形 Jacobian（几何折面，与绕向独立）
    folded = []
    best = None
    quads = 0
    for fi, f in enumerate(F):
        if len(f) != 4:
            continue
        quads += 1
        det = quad_jacobian(V[f])
        if det is None:
            continue
        best = det if best is None else min(best, det)
        if det <= 0:
            folded.append(fi)
    r["quads"] = quads
    r["jacobian"] = {"folded_quads": len(folded),
                     "min_det": None if best is None else round(best, 6)}

    def _ev(fi):
        c = V[F[int(fi)]].mean(axis=0)
        d = {"face": fi, "position": [round(float(x), 4) for x in c], "reason": reason.get(fi, "")}
        if face_nm_edges.get(fi):
            d["nm_edges"] = face_nm_edges[fi]
        return d

    inv = [fi for fi in range(nf) if cls[fi] == C_INVERT]
    jnc = [fi for fi in range(nf) if cls[fi] == C_AT_JUNC]
    unr = [fi for fi in range(nf) if cls[fi] == C_UNRESOLVED]
    if faces_out:
        r["face_codes"] = "".join(CODE_OF_CLASS[cls[fi]] for fi in range(nf))
    r["evidence"] = {
        "inverted": [_ev(fi) for fi in inv[:evidence]],
        "at_junction": [_ev(fi) for fi in jnc[:evidence]],
        "unresolved": [_ev(fi) for fi in unr[:evidence]],
        "folded_quads": folded[:evidence],
    }
    return r


def _junction_faces(F, edges):
    """拓扑意义下的交汇面：贴着 >2 面共享边，或贴着这种边的端点。

    非流形连通块按「共用非流形顶点」并查，只用来**报数**（`nonmanifold_blocks`），
    不往外扩——顶点共享在稠密网格里会一步吞掉整模，那等于把所有面都判成交汇面。
    """
    nm_edges = [(a, b) for (a, b), refs in edges.items() if len(refs) > 2]
    nm_verts = set()
    for a, b in nm_edges:
        nm_verts.add(a)
        nm_verts.add(b)
    junction = set()
    for fi, f in enumerate(F):
        if any(v in nm_verts for v in f):
            junction.add(fi)
    return junction, nm_edges, nm_verts


def _audit_subshell(path, evidence=8, faces_out=False):
    """3B：先把交汇面摘出去，再按**纯流形子壳**定参考方向。

    与 3A 的差别只有一处，但它是根上的：3A 的「件」包含交汇面，于是带非流形边的闭合壳
    整体降级成多数票（T13 缺口）；3B 把交汇面整件摘掉后再并查，剩下的是纯流形子壳，
    闭合的就能用有向体积，交汇面单独记 FLIP_AT_JUNCTION，两边都不冤枉。
    """
    V, F, FN = load_obj(path)
    nf = len(F)
    r = {"file": path, "orient_rev": ORIENT_REV, "mode": "subshell",
         "faces": nf, "verts": int(len(V))}
    if nf == 0:
        r.update(classes={c: 0 for c in CLASSES}, coverage_ratio=0.0,
                 verdict="MEASURED_ONLY")
        return r
    edges = build_edges(F)
    r["boundary_edges"] = sum(1 for refs in edges.values() if len(refs) == 1)
    r["nonmanifold_edges"] = sum(1 for refs in edges.values() if len(refs) > 2)

    junction, nm_edges, nm_verts = _junction_faces(F, edges)
    # 交汇连通块只报数：以非流形顶点为桥，把交汇面并起来
    from topology import union_find as _uf0
    _jf, _jun = _uf0(nf)
    by_v = defaultdict(list)
    for fi in junction:
        for v in F[fi]:
            if v in nm_verts:
                by_v[v].append(fi)
    for _, fs in by_v.items():
        for g in fs[1:]:
            _jun(fs[0], g)
    r["junction_candidate_count"] = len(junction)
    r["nonmanifold_blocks"] = len({_jf(f) for f in junction})

    # 纯流形子壳：只用「两个面都不是交汇面」的 2 面边并查
    _fp, _un = _uf0(nf)
    for (a, b), refs in edges.items():
        if len(refs) != 2:
            continue
        f1, f2 = refs[0][0], refs[1][0]
        if f1 in junction or f2 in junction:
            continue
        _un(f1, f2)
    comp = [(-1 if i in junction else _fp(i)) for i in range(nf)]
    by_comp = defaultdict(list)
    for i, c in enumerate(comp):
        if c != -1:
            by_comp[c].append(i)

    flip, conflicts, deg = _propagate(nf, edges, comp, skip=junction)
    bnd_faces = {refs[0][0] for refs in edges.values() if len(refs) == 1}

    # 参考方向的三档来源（这一档决定「能不能说绝对内外」）：
    #   volume          严格闭合（每条边 2 面且两面都在本子壳内）→ 有向体积，可判绝对朝向
    #   volume_sealed   摘掉交汇面后剩下「被交汇面包边」的壳：无自由边、但有环状口子。
    #                   体量大的壳缺口占比小，体积符号仍可用；必须同时报 `hole_edge_ratio`。
    #   majority        开放片 → 只表示同片相对一致性，**不表示绝对内外**
    # 但 volume_sealed 有一类真实结构会被它误伤：双壁件（内壁+外壁在口沿被交汇面焊住）。
    # 内壁法向朝腔里是结构使然，剥掉外壁后它就是个「整壳朝内」的假像（v1 实测 406 面全红）。
    # 所以再加一道 partner 判据：本壳的边界面在 2 mm 内有别壳的反平行面 → 判为双壁内壁，
    # 退回 majority，不做绝对朝向结论。
    edge_of_face = defaultdict(list)
    for key, refs in edges.items():
        for fi, _ in refs:
            edge_of_face[fi].append(key)

    def _face_normal(fi):
        n = _newell_normal([V[v] for v in F[fi]])
        ln = float(np.linalg.norm(n))
        return n / ln if ln > 0 else np.zeros(3)

    cent = [V[F[i]].mean(axis=0) for i in range(nf)]
    comp_of_face = comp
    ref_mode, hole_ratio = {}, {}
    lining = set()
    inside_out, comp_closed, ambiguous = {}, {}, set()
    for c, faces in by_comp.items():
        n_edges = sum(len(edge_of_face[f]) for f in faces)
        rim = set()
        free = 0
        for f in faces:
            for key in edge_of_face[f]:
                refs = edges[key]
                if len(refs) == 1:
                    free += 1
                    rim.add(key)
                elif any(g in junction for g, _ in refs):
                    rim.add(key)
        hole_ratio[c] = round(len(rim) / max(n_edges, 1), 4)
        if free:
            mode = "majority"
        elif not rim:
            mode = "volume"
        else:
            # 双壁内壁检测：边界面 → 别的子壳里 2 mm 内的反平行面
            border = [f for f in faces
                      if any(any(g in junction for g, _ in edges[key]) for key in edge_of_face[f])]
            sample = border if len(border) <= 24 else border[::max(1, len(border) // 24)][:24]
            partners = 0
            for f in sample:
                nf_ = _face_normal(f)
                best = None
                for g in range(nf):
                    if comp_of_face[g] == c:
                        continue
                    d = float(np.linalg.norm(cent[g] - cent[f]))
                    if best is None or d < best[0]:
                        best = (d, g)
                if best and best[0] < 0.002 and float(np.dot(nf_, _face_normal(best[1]))) < -0.5:
                    partners += 1
            if sample and partners >= 0.5 * len(sample):
                lining.add(c)
                mode = "majority"
            else:
                # 曾经想用「缺口占比小就仍算体积」，实测否掉：剥掉交汇面后双壁件的内壁会剩成
                # 一张无自由边的假闭合壳，体积判据一上去就整壳全红（v1 406 面）。缺口占比不是
                # 结构证据，判不了就说判不了。
                mode = "majority"
        ref_mode[c] = mode
        comp_closed[c] = mode.startswith("volume")
        n_flip = sum(1 for f in faces if flip[f] == 1)
        if mode.startswith("volume"):
            if _signed_volume(V, F, faces, flip) < 0:
                for f in faces:
                    flip[f] = 1 - flip[f] if flip[f] != -1 else -1
                n_flip = sum(1 for f in faces if flip[f] == 1)
            inside_out[c] = n_flip == len(faces)
        else:
            inside_out[c] = False
            if n_flip == len(faces) / 2 and len(faces) > 1:
                ambiguous.add(c)
            elif n_flip > len(faces) / 2:
                for f in faces:
                    flip[f] = 1 - flip[f] if flip[f] != -1 else -1

    cls, reason = {}, {}
    for fi in range(nf):
        if fi in junction:
            cls[fi], reason[fi] = C_AT_JUNC, "贴着非流形边/顶点（拓扑判据），方向歧义不裁决"
            continue
        c = comp[fi]
        if fi in conflicts:
            cls[fi], reason[fi] = C_UNRESOLVED, "纯流形子壳内参考方向传播冲突"
        elif c in ambiguous:
            cls[fi], reason[fi] = C_UNRESOLVED, "开放子壳翻转与未翻各占一半"
        elif flip[fi] == -1:
            cls[fi], reason[fi] = C_UNRESOLVED, "孤立面（子壳内无流形邻面）"
        elif deg[fi] == 0:
            cls[fi], reason[fi] = C_UNRESOLVED, "子壳内没有可对照的邻面"
        elif inside_out.get(c):
            cls[fi], reason[fi] = C_INVERT, "纯流形闭合子壳整体里朝外（有向体积<0）"
        elif flip[fi] == 1:
            cls[fi], reason[fi] = C_INVERT, "与同子壳邻面绕向相反"
        else:
            cls[fi], reason[fi] = C_VALID, ""

    counts = {c: 0 for c in CLASSES}
    for fi in range(nf):
        counts[cls[fi]] += 1
    r["classes"] = counts
    r["coverage_ratio"] = round((nf - counts[C_UNRESOLVED]) / nf, 6)
    r["reference_conflict_faces"] = len(conflicts)
    r["shell_inside_out_count"] = sum(1 for c, v in inside_out.items() if v)
    r["closed_components"] = sum(1 for v in comp_closed.values() if v)
    r["reference_sources"] = {m: sum(1 for v in ref_mode.values() if v == m)
                              for m in ("volume", "volume_sealed", "majority")}
    # 参考强度必须按**面**再报一次，否则 coverage_ratio 会被读成「99.7% 都很确定」。
    # 实测四版：能拿绝对朝向（volume / volume_sealed）的面只占 8–13%，其余靠多数票——
    # 多数票只说明「同片内部一致」，方向本身随「件里掺不掺交汇面」整体翻边（跨资产标定已证）。
    _rf = defaultdict(int)
    for c, faces in by_comp.items():
        _rf[ref_mode.get(c, "none")] += len(faces)
    r["reference_faces"] = {m: int(_rf.get(m, 0))
                            for m in ("volume", "volume_sealed", "majority")}
    r["absolute_reference_face_ratio"] = round(
        (_rf.get("volume", 0) + _rf.get("volume_sealed", 0)) / nf, 6)
    # 结论强度标签：**不是质量阈值，是「有没有绝对证据」的分界**。实测两簇——
    # 丛雨校服/神刀服、茉子校服 4 全为 0.000（一个闭合纯流形子壳都没有），
    # 特莉波卡四版 0.0766–0.1220。两簇之间没有中间样本，所以 2% 只用来分开它们。
    # 为 0 时面级倒置数只能读成「相对读数」，任何「整壳反绕 / 朝向错误」的结论都不成立。
    r["reference_scope"] = ("ABSOLUTE_AVAILABLE"
                            if r["absolute_reference_face_ratio"] >= 0.02 else "RELATIVE_ONLY")
    # AT_JUNC 只是「归类了」，不是「裁决了」：coverage_ratio 沿用 3A 的同一分母（同一口径才可比），
    # 另给一条把 J 也当未裁定的严格覆盖率，防止「覆盖率上升只是因为把判不了的都塞进交汇点」。
    r["coverage_strict_ratio"] = round((nf - counts[C_UNRESOLVED] - counts[C_AT_JUNC]) / nf, 6)
    r["lining_pairs"] = len(lining)
    r["max_hole_edge_ratio"] = round(max(hole_ratio.values()), 4) if hole_ratio else 0.0
    r["components"] = len(by_comp)

    inv_set = [fi for fi in range(nf) if cls[fi] == C_INVERT]
    inv_idx = {f: k for k, f in enumerate(inv_set)}
    from topology import union_find as _uf
    _p2, _u2 = _uf(len(inv_set))
    for (a, b), refs in edges.items():
        if len(refs) != 2:
            continue
        f1, f2 = refs[0][0], refs[1][0]
        if f1 in inv_idx and f2 in inv_idx:
            _u2(inv_idx[f1], inv_idx[f2])
    patches = defaultdict(int)
    groups_dbg = defaultdict(list)
    for f in inv_set:
        patches[_p2(inv_idx[f])] += 1
        groups_dbg[_p2(inv_idx[f])].append(f)
    sizes = sorted(patches.values(), reverse=True)
    r["inverted_patches"] = {"max": sizes[0] if sizes else 0, "count": len(sizes),
                             "ge10": sum(1 for x in sizes if x >= 10)}
    r["largest_inverted_block"] = r["inverted_patches"]["max"]
    # 每个倒置块占它所在子壳多大：接近一半时「多数票」本身没有意义，读数会随着
    # 交互面摘取方式翻边（v4 实测同一张 689 面片，3A 说 302 面反，3B 说另 298 面反）。
    splits = []
    for g, fs in sorted(groups_dbg.items(), key=lambda kv: -len(kv[1]))[:5]:
        c0 = comp[fs[0]]
        fam = len(by_comp[c0])
        splits.append({"block": len(fs), "subshell": fam,
                       "ratio": round(len(fs) / max(fam, 1), 4),
                       "near_tie": abs(len(fs) / max(fam, 1) - 0.5) < 0.1})
    r["inverted_block_ratio"] = splits
    # 「分裂面数」不随多数票方向变：一张片里反对票永远等于少数那一侧。
    # 这是唯一能跨口径搬的字段——3A/3B 对同一张片可能各指一侧（302 vs 298），
    # 但「少数侧有多少面」是可比的（差值即两边对交汇面的处理差异）。
    disag = []
    for c0, faces in sorted(by_comp.items(), key=lambda kv: -len(kv[1]))[:8]:
        n_inv = sum(1 for f in faces if cls[f] == C_INVERT)
        n = len(faces)
        if n >= 20 and min(n_inv, n - n_inv) >= 10:
            disag.append({"subshell_faces": n, "inverted": n_inv,
                          "disagreement": min(n_inv, n - n_inv),
                          "split_ratio": round(min(n_inv, n - n_inv) / n, 4),
                          "reference": ref_mode.get(c0)})
    r["sheet_splits"] = disag[:8]
    # 焊接口径前置：判绕向靠的是「面与面共边」。单面件占比过高时，网格其实没焊起来，
    # 这时的 0 倒置不代表资产干净，只代表没有邻面可对照。
    lone = sum(1 for f in range(nf) if deg[f] == 0)
    r["faces_without_manifold_neighbor"] = lone
    r["mesh_welded_ratio"] = round(1 - lone / nf, 6) if nf else 0.0
    r["inverted_block_count"] = r["inverted_patches"]["count"]

    folded, best, quads = [], None, 0
    for fi, f in enumerate(F):
        if len(f) != 4:
            continue
        quads += 1
        det = quad_jacobian(V[f])
        if det is None:
            continue
        best = det if best is None else min(best, det)
        if det <= 0:
            folded.append(fi)
    r["quads"] = quads
    r["jacobian"] = {"folded_quads": len(folded),
                     "min_det": None if best is None else round(best, 6)}

    if faces_out:
        r["face_codes"] = "".join(CODE_OF_CLASS[cls[fi]] for fi in range(nf))

    def _ev(fi):
        c = V[F[int(fi)]].mean(axis=0)
        return {"face": fi, "position": [round(float(x), 4) for x in c],
                "reason": reason.get(fi, "")}
    r["evidence"] = {"inverted": [_ev(fi) for fi in inv_set[:evidence]],
                     "at_junction": [_ev(fi) for fi in range(nf) if cls[fi] == C_AT_JUNC][:evidence],
                     "folded_quads": folded[:evidence]}
    r["verdict"] = "MEASURED_ONLY"
    return r


def face_codes(path, evidence=0, intersect=False):
    """**公开契约**：3B 面级分类结果，返回体保证带 `face_codes` 与 `orient_rev`。

    为什么要有这层包装（而不是让下游直接调 `_audit_subshell(faces_out=True)`）：

    1. `_audit_subshell` 默认 `faces_out=False`，忘传就静默少一个字段——`orient_components`
       是跨文件调用方，靠「记得传参」不叫契约。这里把 `faces_out` 钉死，字段缺失当场抛。
    2. 逐面码的字符集与 `CODE_OF_CLASS` 同源，长度必须等于面数。两者之一被改动而没同步，
       下游的块分类会**静默错位**（码位整体位移，块边界全错），比抛异常危险得多。
    3. `orient_rev` 随结果返回。口径一改（`ORIENT_REV` 升版），旧快照与旧报告的逐面码
       就不能和新代码混用；调用方拿到 rev 才能拒绝陈旧数据，而不是比数字大小。

    返回：`_audit_subshell` 的完整结果（含 classes / coverage_ratio / measurement_contract /
    sheet_splits / verdict=MEASURED_ONLY 等），加 `face_codes`。
    """
    r = _audit_subshell(path, evidence=evidence, faces_out=True)
    codes = r.get("face_codes")
    if codes is None:
        raise RuntimeError("[orient_audit] face_codes 缺失：_audit_subshell 的 faces_out 语义被改动了")
    if len(codes) != int(r.get("faces") or 0):
        raise RuntimeError("[orient_audit] face_codes 长度 %d ≠ 面数 %r：码表与面序不同步"
                           % (len(codes), r.get("faces")))
    bad = set(codes) - set(CODE_OF_CLASS.values())
    if bad:
        raise RuntimeError("[orient_audit] face_codes 出现未登记字符 %r（码表被改而契约没跟）" % sorted(bad))
    if intersect:
        # 两口径交集：只有 3A（件含交汇面）与 3B（先摘交汇面）**都判倒置**的面才算硬证据。
        # 实测 v4：777 / 773 两个总数只差 4，但交集只有 475——302 被 3B 平反、298 被 3B 新判，
        # 两个大数对冲成一个小差。所以「两边总数接近」根本不是稳定性证据（矩阵 §5.10）。
        a = audit(path, evidence=0, faces_out=True)["face_codes"]
        if len(a) != len(codes):
            raise RuntimeError("[orient_audit] 3A/3B 面数不一致（%d vs %d）：两口径不可比"
                               % (len(a), len(codes)))
        both = sum(1 for x, y in zip(a, codes) if x == "I" and y == "I")
        r["inverted_by_confidence_faces"] = {
            "both": both,
            "only_3a": sum(1 for x, y in zip(a, codes) if x == "I" and y != "I"),
            "only_3b": sum(1 for x, y in zip(a, codes) if x != "I" and y == "I"),
        }
        r["inverted_intersect_faces"] = both
        r["inverted_intersect_ratio"] = round(both / max(len(codes), 1), 6)
    return r

def _argv(argv):
    """→ (位置参数, {键: 值})。`--k=v` 与 `--k v` 都认。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            if "=" in a:
                k, v = a[2:].split("=", 1)
                kv[k.replace("-", "_")] = v
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                kv[a[2:].replace("-", "_")] = argv[i + 1]
                i += 1
            else:
                kv[a[2:].replace("-", "_")] = "1"
        else:
            pos.append(a)
        i += 1
    return pos, kv


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = _argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/orient_audit.py <x.obj> [--json out.json] [--evidence=8]")
        return 2
    path = pos[0]
    if not os.path.exists(path):
        print("orient_audit: 找不到 %s" % path)
        return 2
    _fo = bool(kv.get("faces_json"))
    if kv.get("subshell"):
        r = face_codes(path, evidence=int(kv.get("evidence", 8) or 8),
                       intersect=bool(kv.get("intersect")))
    else:
        r = audit(path, evidence=int(kv.get("evidence", 8) or 8), faces_out=_fo)
    if kv.get("json"):
        with open(kv["json"], "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
    # `--faces-json` 曾经**只当开关用**：给了 `-faces-json out.json` 也不写那个文件，
    # 逐面码只跟着 `--json` 一起落盘。名字写着路径、行为却是布尔，属于同一类
    # 「名不副实」问题（矩阵 §5.8 第三条）。现在两种用法都认：
    #   `--faces-json`            → 只在 --json 里带 face_codes（旧行为）
    #   `--faces-json out.json`   → 另写一份只含逐面码的轻文件（几万面时省掉整份读数）
    _fj = kv.get("faces_json")
    if _fj and _fj not in ("1", "true", "yes") and (str(_fj).endswith(".json") or os.sep in str(_fj)):
        payload = {"file": r.get("file"), "orient_rev": r.get("orient_rev"),
                   "mode": r.get("mode"), "faces": r.get("faces"),
                   "classes": r.get("classes"), "face_codes": r.get("face_codes")}
        with open(_fj, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        print("逐面码 → %s" % _fj)
    c = r["classes"]
    print("ORIENT %s：%d 面 / %d 件" % (os.path.basename(path), r["faces"], r["components"]))
    print("        有效 %d ｜ 真倒置 %d ｜ 交汇点候选 %d ｜ 判不了 %d ｜ 覆盖率 %.1f%%"
          % (c[C_VALID], c[C_INVERT], c[C_AT_JUNC], c[C_UNRESOLVED], 100 * r["coverage_ratio"]))
    print("        闭合壳 %d（里朝外 %d）｜ 非流形边 %d ｜ 参考冲突 %d ｜ 四边面折面 %d/%d"
          % (r["closed_components"], r["shell_inside_out_count"], r["nonmanifold_edges"],
             r["reference_conflict_faces"], r["jacobian"]["folded_quads"], r["quads"]))
    if r.get("inverted_by_confidence_faces"):
        d = r["inverted_by_confidence_faces"]
        print("        硬证据（3A∩3B 都判倒置）%d 面 = 全模 %.2f%%｜仅 3A %d｜仅 3B %d｜参考强度 %s"
              % (d["both"], 100 * r["inverted_intersect_ratio"], d["only_3a"], d["only_3b"],
                 r.get("reference_scope")))
    return 0


if __name__ == "__main__":
    sys.exit(main())