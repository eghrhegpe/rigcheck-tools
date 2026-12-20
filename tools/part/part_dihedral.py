# AI生成
"""D-01：二面角只在「共享边」上有定义，角邻接（仅共用顶点）没有二面角。

2026-12-15 G3 C 档事故：`max_vertex_ring_angle`（顶点 1 环最大夹角）被当作
折边否决依据，把 6 个三条边全部 ≤17.6° 的平坦面判成「存在折边」。根因是
二面角需要一条公共边；只共用角点的两个面之间夹角是顶点法线夹角，混进来会
把平坦大面判死。本模块把两种关系分开命名，禁止再用顶点环代替边二面角。

对外只暴露：
  edge_dihedral(f)     → 共享边邻接的二面角（唯一可作折边判据的量）
  vertex_ring_angle(f) → 顶点邻接夹角（仅供诊断，带 DEPRECATED 语义）
"""
from __future__ import annotations

import math

DEPRECATED_VERTEX_RING = "vertex_ring_angle：仅共用顶点的邻接夹角，不是二面角，禁止作折边否决依据"


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    n = math.sqrt(_dot(a, a))
    return a if n <= 1e-12 else (a[0] / n, a[1] / n, a[2] / n)


def face_normal(verts, face):
    """纽厄尔法向；退化面返回 (0,0,0)。verts 0-based，face 为顶点下标序列。"""
    p = [verts[i] for i in face]
    if len(p) >= 3:
        n = _cross(_sub(p[1], p[0]), _sub(p[2], p[0]))
        if _dot(n, n) > 1e-24:
            return _norm(n)
    nx = ny = nz = 0.0
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    return _norm((nx, ny, nz))


def face_normals(verts, faces):
    """返回 {1-based face_id: 单位法向}。"""
    out = {}
    for i, f in enumerate(faces, 1):
        v = [vi - 1 for vi in (f[0] if isinstance(f, tuple) and isinstance(f[0], (tuple, list)) else f)]
        out[i] = face_normal(verts, v)
    return out


def edge_map(verts, faces):
    """{(vi, vj) 升序: [face_id...]}；vi/vj 为 1-based 顶点号。"""
    em = {}
    for i, f in enumerate(faces, 1):
        v = list(f[0] if isinstance(f, tuple) and isinstance(f[0], (tuple, list)) else f)
        for a in range(len(v)):
            k = tuple(sorted((v[a], v[(a + 1) % len(v)])))
            em.setdefault(k, []).append(i)
    return em


def angle_deg(na, nb):
    c = max(-1.0, min(1.0, _dot(na, nb)))
    return math.degrees(math.acos(c))


def edge_dihedral(faces, normals, em, f):
    """共享边邻接的二面角：[(angle_deg, neighbor_face_id, [vi, vj])...]，按角度降序。

    只共用顶点、不共用边的邻居不在此列——它们没有二面角。
    """
    v = list(faces[f - 1][0] if isinstance(faces[f - 1], tuple) and isinstance(faces[f - 1][0], (tuple, list)) else faces[f - 1])
    res = []
    for a in range(len(v)):
        k = tuple(sorted((v[a], v[(a + 1) % len(v)])))
        for o in em.get(k, []):
            if o == f:
                continue
            res.append((angle_deg(normals[f], normals[o]), o, [k[0], k[1]]))
    res.sort(key=lambda t: -t[0])
    return res


def edge_stats(faces, normals, em, f):
    e = edge_dihedral(faces, normals, em, f)
    angs = [t[0] for t in e]
    med = sorted(angs)[len(angs) // 2] if angs else 0.0
    return {
        "n_edge_neighbors": len(e),
        "max_edge_angle": angs[0] if angs else 0.0,
        "median_edge_angle": med,
        "edges": [{"neighbor": t[1], "edge": t[2], "angle": round(t[0], 2)} for t in e],
        "basis": "shared_edge",
    }


def vertex_ring(verts, faces, f):
    """与 f 共用至少一个顶点的面（含只共用角点的）。仅诊断用。"""
    v = set(faces[f - 1][0] if isinstance(faces[f - 1], tuple) and isinstance(faces[f - 1][0], (tuple, list)) else faces[f - 1])
    out = set()
    for i, g in enumerate(faces, 1):
        if i == f:
            continue
        gv = set(g[0] if isinstance(g, tuple) and isinstance(g[0], (tuple, list)) else g)
        if v & gv:
            out.add(i)
    return out


def vertex_ring_angle(faces, normals, f, ring):
    """顶点邻接最大夹角。**不是二面角**，见 DEPRECATED_VERTEX_RING。"""
    angs = [angle_deg(normals[f], normals[o]) for o in ring]
    return max(angs) if angs else 0.0
