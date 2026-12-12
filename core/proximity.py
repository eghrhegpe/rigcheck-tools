"""双向表面距离的单一实现（trimesh 精确点到面，不是顶点采样近似）。

为什么单列：判「两份 obj 是不是同一个资产」只有这一把尺能用。
布线质量（quadq）和缺陷账（defect_inv）都测不出**几何漂移**——
一件东西布线可以全对、缺陷可以全 0，但已经不是原来那个模型了。

口径（对齐 quad-retopology 的 `surface_report`）：
  正向 a_to_b = A 的每个顶点到 B 表面的最近距离    → A 有没有跑偏
  反向 b_to_a = B 表面按面积均匀采样后到 A 的距离  → B 有没有被漏掉形状
  两者都除以 A 的平均边长 h，所以跨尺度可比（215mm 手办与 1.6m 角色同一门槛）。

为什么用 trimesh.proximity 而不是 cKDTree：cKDTree 只能查「到最近采样点」的距离，
面心采样在 h≈8mm 的面片上误差就有 1–2mm，正好落在判据要分辨的量级上。
trimesh 走 BVH 精确解算点到三角形，2 万点 1.1s（实测），代价可以接受。

参考量级（本库实测）：
  同一份文件的副本            0.000h
  同资产不同版本（v1 ↔ v3）   2.4h（≈19mm）
"""
from __future__ import annotations

import numpy as np

from core import topo as _topo


def tri_faces(faces):
    """任意多边形面表 → 三角面 (m,3)。四边面按 (a,b,c)+(a,c,d) 扇三角化。

    trimesh 只吃三角面；本库 obj 是三角/四边混合（四边占 78–87%），必须转。
    """
    out = []
    for f in faces:
        k = len(f)
        for i in range(1, k - 1):
            out.append((f[0], f[i], f[i + 1]))
    return np.asarray(out, dtype=np.int64) if out else np.zeros((0, 3), dtype=np.int64)


def _stats(d, h):
    d = np.asarray(d, dtype=float)
    d = d[np.isfinite(d)]
    if d.size == 0:
        return {"count": 0}
    r = d / max(h, 1e-30)
    return {"count": int(d.size),
            "med_mm": round(float(np.median(d)) * 1000, 3),
            "p95_mm": round(float(np.percentile(d, 95)) * 1000, 3),
            "max_mm": round(float(d.max()) * 1000, 3),
            "med_h": round(float(np.median(r)), 4),
            "p95_h": round(float(np.percentile(r, 95)), 4),
            "max_h": round(float(r.max()), 4)}


def surface_dev(Va, Fa, Vb, Fb, samples=30000):
    """→ dict(h_mm, a_to_b, b_to_a, uncovered_ratio, tris_a, tris_b)。

    Va/Fa 是被测件，Vb/Fb 是参考件。两边都会三角化。
    """
    import trimesh

    Va = np.asarray(Va, dtype=float)
    Vb = np.asarray(Vb, dtype=float)
    Ta, Tb = tri_faces(Fa), tri_faces(Fb)
    if not len(Ta) or not len(Tb):
        raise ValueError("空网格：三角化后没有面")
    Ma = trimesh.Trimesh(vertices=Va, faces=Ta, process=False)
    Mb = trimesh.Trimesh(vertices=Vb, faces=Tb, process=False)

    E = _topo.face_edge_counts(Fa)[0]
    L = _topo.edge_lengths(Va, E) if len(E) else np.zeros(0)
    h = float(L.mean()) if L.size else 1.0

    _, d_fwd, _ = trimesh.proximity.closest_point(Mb, Va)
    n = int(min(samples, max(1, len(Vb))))
    samp = Mb.sample(n)
    pts = samp[0] if isinstance(samp, (tuple, list)) else samp   # 不同 trimesh 版本返回元组长度不同
    _, d_bwd, _ = trimesh.proximity.closest_point(Ma, np.asarray(pts, dtype=float))

    r_bwd = np.asarray(d_bwd, dtype=float) / max(h, 1e-30)
    return {
        "h_mm": round(h * 1000, 3),
        "tris_a": int(len(Ta)), "tris_b": int(len(Tb)),
        "a_to_b": _stats(d_fwd, h),
        "b_to_a": _stats(d_bwd, h),
        "uncovered_ratio": round(float(np.mean(r_bwd > 1.0)), 4),
        "note": "距离除以 A 的平均边长；uncovered = 参考面上离 A 超过 1h 的采样点占比",
    }
