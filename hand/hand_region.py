"""MASK-v1 单一事实源（§二十.129.2）。交付链与门禁都必须 import 这里，
禁止各自实现同名特征——同名不同算法就是两个特征，skew 会静默。

冻结点：
  MASK-v1 = DOMAIN-v1 ∧ t∈[0.15,1.0] ∧ 径向 ≤0.55·L_palm
  - 锚点 origin = 掌区点云沿掌轴的 lo 端（不是骨 head）
  - 尺度 L_palm = 掌轴投影跨度（不是骨长 L_bone）
  - 掌轴 u = 掌区点云最大方差方向（线向），横向 v,w = 次轴
DOMAIN-v1 只用于"哪些顶点算 crosstalk"，不可用来判"该归手链"。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import math, json
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
from mathutils import Vector

VERSION = "MASK-v1"
VERSION2 = "MASK-v2"   # 候选：轴=前臂指向，尺度=掌长(head->中指骨根)；不改 v1
RAD_EST = 0.65      # 估计域半径（×L_bone）
TMIN = 0.15
RTOL = 0.55


def _jacobi(M):
    A = [r[:] for r in M]
    V = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(60):
        if abs(A[0][1]) + abs(A[0][2]) + abs(A[1][2]) < 1e-15:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(A[p][q]) < 1e-17:
                continue
            th = (A[q][q] - A[p][p]) / (2 * A[p][q])
            t = (1 if th >= 0 else -1) / (abs(th) + math.sqrt(th * th + 1))
            c = 1 / math.sqrt(t * t + 1)
            s = t * c
            for k in range(3):
                akp, akq = A[k][p], A[k][q]
                A[k][p], A[k][q] = c * akp - s * akq, s * akp + c * akq
            for k in range(3):
                apk, aqk = A[p][k], A[q][k]
                A[p][k], A[q][k] = c * apk - s * aqk, s * apk + c * aqk
            for k in range(3):
                vkp, vkq = V[k][p], V[k][q]
                V[k][p], V[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    vals = [A[i][i] for i in range(3)]
    vecs = [Vector((V[0][i], V[1][i], V[2][i])).normalized() for i in range(3)]
    idx = sorted(range(3), key=lambda i: -vals[i])
    return [vals[i] for i in idx], [vecs[i] for i in idx]


def palm_frame(co, head, tail):
    """返回 dict(origin, u, v, w, Lpalm, lam, n)。锚点/尺度即上面冻结的口径。"""
    L = (tail - head).length
    u0 = (tail - head) / L
    pts = []
    for c in co:
        d = c - head
        tc = min(max(d.dot(u0), 0.0), L)
        if tc / L >= TMIN and (d - u0 * tc).length <= RAD_EST * L:
            pts.append(c)
    n = len(pts)
    if n < 20:
        return None
    c0 = sum(pts, Vector((0, 0, 0))) / n
    M = [[0.0] * 3 for _ in range(3)]
    for q in pts:
        d = q - c0
        for a in range(3):
            for b in range(3):
                M[a][b] += d[a] * d[b] / n
    lam, vecs = _jacobi(M)
    u = vecs[0]
    if u.dot(u0) < 0:
        u = -u
    v = vecs[1]
    w = u.cross(v).normalized()
    proj = [(q - c0).dot(u) for q in pts]
    lo = min(proj)
    Lp = (max(proj) - lo) or 1e-6
    return dict(origin=c0 + u * lo, u=u, v=v, w=w, Lpalm=Lp, lam=lam, n=n)


def mask_indices(co, fr):
    """MASK-v1：t∈[0.15,1.0] ∧ 径向 ≤0.55·L_palm（锚点/尺度来自 palm_frame）。"""
    o, u, v, w, Lp = fr["origin"], fr["u"], fr["v"], fr["w"], fr["Lpalm"]
    out = []
    for i, c in enumerate(co):
        d = c - o
        tc = d.dot(u)
        if not (TMIN <= tc / Lp <= 1.0):
            continue
        rad = (d - u * tc).length
        if rad <= RTOL * Lp:
            out.append(i)
    return out


def digest(idx):
    return text_digest(",".join(map(str, sorted(idx))), short=16)


def palm_frame_v2(co, head, axis, Lpalm_hint):
    """MASK-v2 候选域：轴由前臂指向给出（不读 tail），尺度由掌长给出。

    与 palm_frame 同一 PCA 细化逻辑，只是 u0 / L 的来源从 head->tail 换成外部给定，
    从而不依赖那条普遍飘走的 tail。
    """
    u0 = axis.normalized()
    L = float(Lpalm_hint)
    if L <= 1e-6:
        return None
    pts = []
    for c in co:
        d = c - head
        tc = min(max(d.dot(u0), 0.0), L)
        if tc / L >= TMIN and (d - u0 * tc).length <= RAD_EST * L:
            pts.append(c)
    n = len(pts)
    if n < 20:
        return None
    c0 = sum(pts, Vector((0, 0, 0))) / n
    M = [[0.0] * 3 for _ in range(3)]
    for q in pts:
        d = q - c0
        for a in range(3):
            for b in range(3):
                M[a][b] += d[a] * d[b] / n
    lam, vecs = _jacobi(M)
    u = vecs[0]
    if u.dot(u0) < 0:
        u = -u
    v = vecs[1]
    w = u.cross(v).normalized()
    proj = [(q - c0).dot(u) for q in pts]
    lo = min(proj)
    Lp = (max(proj) - lo) or 1e-6
    return dict(origin=c0 + u * lo, u=u, v=v, w=w, Lpalm=Lp, lam=lam, n=n,
                version=VERSION2, axis_src="forearm")
