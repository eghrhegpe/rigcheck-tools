# -*- coding: utf-8 -*-
"""uv_swap_core.py — uv_swap 的纯函数部分（不 import bpy，可在普通 python 下测）

包含：OBJ 读取、Blender→OBJ 坐标换算、面键、UV 空间棋盘、逐面重采样。
Blender 侧的胶水（改 UV 层、存图、开 blend）在 uv_swap_blend.py 里。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np


def read_obj(path):
    V, VT, F = [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("vt "):
            VT.append([float(x) for x in line.split()[1:3]])
        elif line.startswith("f "):
            vs, ts = [], []
            for tok in line.split()[1:]:
                q = tok.split("/")
                v = int(q[0])
                # OBJ 负索引相对「当前已读顶点/vt 数」（-1 = 最后一个）；保留负数会被下游 -1 误读成别的顶点
                vs.append(v if v > 0 else len(V) + v + 1)
                if len(q) > 1 and q[1]:
                    t = int(q[1])
                    ts.append(t if t > 0 else len(VT) + t + 1)
                else:
                    ts.append(0)
            if len(vs) == 3:
                F.append((vs, ts))
    return np.array(V, float), np.array(VT, float), F


def to_obj_space(co):
    """Blender 是 Z-up，导出的 OBJ 是 Y-up：obj = (x, z, -y)。不转这一步，面键一个都对不上。"""
    return (co[0], co[2], -co[1])


def face_key(coords, q):
    return tuple(sorted(tuple(int(round(c / q)) for c in p) for p in coords))


def build_index(V, F, q):
    """面键 -> [(面序号, 该面各角坐标)]"""
    idx = {}
    for fi, (vs, _ts) in enumerate(F):
        coords = [V[v - 1] for v in vs]
        idx.setdefault(face_key(coords, q), []).append((fi, coords))
    return idx


def checker_image(res, cells=8):
    """UV 空间的棋盘 + 四条色带（标 u/v 方向，能看出旋转/翻转）"""
    y, x = np.mgrid[0:res, 0:res]
    u = (x + 0.5) / res
    v = (y + 0.5) / res
    cell = ((u * cells).astype(int) + (v * cells).astype(int)) % 2
    img = np.where(cell[..., None] == 0, np.array([0.85, 0.85, 0.85]), np.array([0.15, 0.15, 0.15]))
    img[u < 0.02] = np.array([1.0, 0.2, 0.2])
    img[u > 0.98] = np.array([0.2, 1.0, 0.2])
    img[v < 0.02] = np.array([0.2, 0.4, 1.0])
    return img.astype(np.float32)


def chart_ids_of_faces(dst_uv, nd=5):
    """按 UV 角位置把面并成岛（R4）：共享任一**量化 UV 位置**的两张面必属同一岛。

    节点空间 = 面（完整域 0..nf-1）；邻接判据由本函数自己声明：每个面的三个角各自量化成
    `(round(u, nd), round(v, nd))`，两个不同面只要有一个键相同就连一条无向边。
    只要一个角撞上就并——**不要求**共享边、共享顶点或 3D 接触；键可以传递（xatlas/OptCuts
    不会让两岛共享角，所以这条判据在正常资产上不会误并）。

    连通分量交给 `core.topo.face_components`；返回分区标签，**标签值不是业务编号**
    （旧版返回并查集根下标，值必然不同；消费者只做相等比较，见 UF-03）。
    """
    from core.topo import face_components

    n = len(dst_uv)
    first = {}
    pairs = []
    for fi in range(n):
        t = dst_uv[fi]
        for k in range(3):
            key = (round(float(t[k, 0]), nd), round(float(t[k, 1]), nd))
            j = first.setdefault(key, fi)   # 每个键只记首面，后续面与首面连即可
            if j != fi:
                pairs.append((fi, j))
    return face_components(n, pairs)[0]


def _grow(out, mask, owner, steps, iters):
    """各向异性膨胀：每轮沿 steps 里的偏移走一步，颜色按有效邻居平均，owner 跟着最近的邻居走"""
    for _ in range(iters):
        acc = out.copy()
        cnt = mask.astype(np.float32)
        own_acc = np.full(owner.shape, -1, np.int64)
        for dx, dy in steps:
            m = np.roll(np.roll(mask, dx, axis=1), dy, axis=0)
            acc += np.roll(np.roll(out * mask[..., None], dx, axis=1), dy, axis=0)
            cnt += m.astype(np.float32)
            o = np.roll(np.roll(owner, dx, axis=1), dy, axis=0)
            own_acc = np.where((own_acc < 0) & m, o, own_acc)
        newly = (~mask) & (cnt > 0)
        if not newly.any():
            break
        out[newly] = acc[newly] / cnt[newly][:, None]
        owner[newly] = own_acc[newly]
        mask = mask | newly
    return out, mask, owner


def _nearest_other(out, mask, owner, hops=8):
    """每个像素找「最近的不同岛像素」的颜色（用于跨缝软混合）；找不到的留空"""
    alt = np.zeros_like(out)
    found = np.zeros(mask.shape, bool)
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)]
    cur_color = out.copy()
    for _ in range(hops):
        cand = np.zeros_like(out)
        have = np.zeros(mask.shape, bool)
        for dx, dy in steps:
            c = np.roll(np.roll(cur_color, dx, axis=1), dy, axis=0)
            o = np.roll(np.roll(owner, dx, axis=1), dy, axis=0)
            m = np.roll(np.roll(mask, dx, axis=1), dy, axis=0)
            ok = m & (o != owner) & (~have)
            cand[ok] = c[ok]
            have |= ok
        add = have & (~found) & mask
        alt[add] = cand[add]
        found |= add
        if found.all():
            break
        # 下一轮从「已找到」的像素继续往外传，保证是最近的那层
        cur_color = np.where(found[..., None], alt, cur_color)
    return alt, found


def border_distance(owner, mask, steps=None, rounds=6):
    """像素到「自己岛以外」的距离（轮数近似，够 2–3px 的软混合用）"""
    dist = np.full(mask.shape, rounds + 1, np.int32)
    inner = mask.copy()
    for r in range(1, rounds + 1):
        hit = np.zeros(mask.shape, bool)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            o = np.roll(np.roll(owner, dx, axis=1), dy, axis=0)
            m = np.roll(np.roll(mask, dx, axis=1), dy, axis=0)
            hit |= (~m) | (o != owner)
        nxt = inner & hit & (dist > r)
        dist[nxt] = r
        inner = inner & (~nxt)
        if not inner.any():
            break
    return dist


def bake_by_faces(src_uv, dst_uv, src_img, res, pad_iters=8, aniso=(1, 1), blend=0,
                  return_diag=False):
    """同一批面在两套 UV 下的逐面重采样：像素的 (a,b) 直接搬到旧 UV 上取样。

    src_uv / dst_uv: (m,3,2)；src_img: (h,w,3)，第 0 行 = v≈0。
    aniso=(ax,ay)：膨胀沿 y 每轮走 ay 像素（发丝方向可用 (1,3) 拉长）；blend=N 时，
    岛边界内 N 像素做跨岛软混合（把邻岛采样按距离权重混进来）。
    返回 (图像, 覆盖掩码)；return_diag 时多给 {"owner","dist","alt","found"}。
    """
    h, w = src_img.shape[:2]
    out = np.zeros((res, res, 3), np.float32)
    mask = np.zeros((res, res), bool)
    chart = chart_ids_of_faces(dst_uv)
    owner = np.full((res, res), -1, np.int64)
    for t_src, t_dst, cid in zip(src_uv, dst_uv, chart):
        x0 = np.floor(t_dst[:, 0].min() * res).astype(int) - 1
        x1 = np.ceil(t_dst[:, 0].max() * res).astype(int) + 1
        y0 = np.floor(t_dst[:, 1].min() * res).astype(int) - 1
        y1 = np.ceil(t_dst[:, 1].max() * res).astype(int) + 1
        x0 = max(x0, 0); y0 = max(y0, 0); x1 = min(x1, res - 1); y1 = min(y1, res - 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        px = xs / res
        py = ys / res
        (ax, ay), (bx, by), (cx, cy) = t_dst
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        l0 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
        l1 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
        l2 = 1.0 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not inside.any():
            continue
        sx = l0 * t_src[0, 0] + l1 * t_src[1, 0] + l2 * t_src[2, 0]
        sy = l0 * t_src[0, 1] + l1 * t_src[1, 1] + l2 * t_src[2, 1]
        fx = np.clip(sx * w - 0.5, 0, w - 1)
        fy = np.clip(sy * h - 0.5, 0, h - 1)
        ix = np.floor(fx).astype(int); iy = np.floor(fy).astype(int)
        tx = fx - ix; ty = fy - iy
        ix1 = np.minimum(ix + 1, w - 1); iy1 = np.minimum(iy + 1, h - 1)
        col = ((1 - tx)[..., None] * (1 - ty)[..., None] * src_img[iy, ix]
               + tx[..., None] * (1 - ty)[..., None] * src_img[iy, ix1]
               + (1 - tx)[..., None] * ty[..., None] * src_img[iy1, ix]
               + tx[..., None] * ty[..., None] * src_img[iy1, ix1])
        gx = xs.astype(int); gy = ys.astype(int)
        out[gy[inside], gx[inside]] = col[inside]
        mask[gy[inside], gx[inside]] = True
        owner[gy[inside], gx[inside]] = cid

    core = mask.copy()          # 真实上色面（不含 padding）：边界判定必须只用它
    ax, ay = max(int(aniso[0]), 1), max(int(aniso[1]), 1)
    # 各向异性只改「走多少轮」，不改邻居定义——跳步会在 2×2 取样里留下空洞，
    # 实测跳步版反而把出岛 tap 从 62.6% 抬到 64.6%。
    out, mask, owner = _grow(out, mask, owner, [(1, 0), (-1, 0), (0, 1), (0, -1)], pad_iters)
    if ay > 1:
        out, mask, owner = _grow(out, mask, owner, [(0, 1), (0, -1)], pad_iters * (ay - 1))
    if ax > 1:
        out, mask, owner = _grow(out, mask, owner, [(1, 0), (-1, 0)], pad_iters * (ax - 1))

    diag = {}
    if blend > 0:
        dist = border_distance(owner, mask)
        alt, found = _nearest_other(out, mask, owner, hops=blend + 2)
        wgt = np.clip((blend - dist + 1) / float(blend), 0, 1) * 0.5
        use = mask & found & (dist <= blend)
        wv = wgt[use][:, None]
        out[use] = (1 - wv) * out[use] + wv * alt[use]
        diag.update({"dist": dist, "alt": alt, "found": found, "blend_px": blend})
    if return_diag:
        diag.update({"owner": owner, "mask": mask, "core": core})
        return out, mask, diag
    return out, mask


def seam_gap(img, owner, mask, dist, rounds=1, alt=None):
    """缝处残差：岛边界像素 vs 最近邻岛颜色 |Δ|（0–255，mean/p99/max）。

    alt 必须传「混合前」算出来的那份，否则量的是自己的结果，会自证为零。
    """
    sel = mask & (dist <= rounds)
    if not sel.any():
        return {"n": 0}
    if alt is None:
        alt, found = _nearest_other(img, mask, owner, hops=rounds + 2)
    else:
        found = np.ones(mask.shape, bool)
    sel = sel & found
    if not sel.any():
        return {"n": 0}
    d = np.abs(img[sel] - alt[sel]) * 255.0
    per = d.max(axis=1)
    return {"n": int(sel.sum()), "mean": float(per.mean()),
            "p99": float(np.percentile(per, 99)), "max": float(per.max())}

def _bary3(p, a, b, c):
    """p 在三角形 abc（3D）里的重心坐标；退化时返回 None"""
    v0, v1, v2 = b - a, c - a, p - a
    d00 = v0 @ v0; d01 = v0 @ v1; d11 = v1 @ v1
    d20 = v2 @ v0; d21 = v2 @ v1
    den = d00 * d11 - d01 * d01
    if abs(den) < 1e-20:
        return None
    l1 = (d11 * d20 - d01 * d21) / den
    l2 = (d00 * d21 - d01 * d20) / den
    return np.array([1.0 - l1 - l2, l1, l2])


def feather_across_seams(out, src_uv, dst_uv, src_img, pos, res, blend_px=3, max_w=0.5):
    """跨缝羽化：对每个「切开的 3D 边」，把面 i 靠近该边的像素，按 3D 对应关系
    到邻面 j 的旧 UV 上再取一次样，按到边距离加权混进来。

    这是真正的跨缝混合——不依赖两岛在图集里挨着（大多数岛边界对着空白）。
    pos: (m,3,3) 每面的三个 3D 顶点。
    """
    h, w = src_img.shape[:2]
    chart = chart_ids_of_faces(dst_uv)
    # 3D 边 → 面列表
    def ekey(a, b):
        a, b = tuple(np.round(a, 6)), tuple(np.round(b, 6))
        return (a, b) if a <= b else (b, a)
    edge_faces = {}
    for fi in range(len(pos)):
        for k in range(3):
            edge_faces.setdefault(ekey(pos[fi, k], pos[fi, (k + 1) % 3]), []).append((fi, k))
    filled = 0
    for key, holders in edge_faces.items():
        if len(holders) != 2:
            continue
        (i, ki), (j, kj) = holders
        if chart[i] == chart[j]:
            continue
        for (fa, ka), (fb, kb) in (((i, ki), (j, kj)), ((j, kj), (i, ki))):
            A = pos[fa, ka]; B = pos[fa, (ka + 1) % 3]; C = pos[fa, (ka + 2) % 3]
            t_src_f = src_uv[fa]; t_dst_f = dst_uv[fa]
            # 该边在 UV 里的长度 → 像素宽度（近似，用对顶点到边的 UV 距离）
            e_uv = t_dst_f[(ka + 1) % 3] - t_dst_f[ka]
            e_len = float(np.linalg.norm(e_uv))
            if e_len < 1e-9:
                continue
            w_uv = t_dst_f[(ka + 2) % 3] - t_dst_f[ka]
            h_uv = abs(e_uv[0] * w_uv[1] - e_uv[1] * w_uv[0]) / e_len   # 对顶点到该边的 UV 距离
            h_px = h_uv * res
            if h_px < 1.0:                                              # 退化窄条跳过
                continue
            x0 = np.floor(t_dst_f[:, 0].min() * res).astype(int) - 1
            x1 = np.ceil(t_dst_f[:, 0].max() * res).astype(int) + 1
            y0 = np.floor(t_dst_f[:, 1].min() * res).astype(int) - 1
            y1 = np.ceil(t_dst_f[:, 1].max() * res).astype(int) + 1
            x0 = max(x0, 0); y0 = max(y0, 0); x1 = min(x1, res - 1); y1 = min(y1, res - 1)
            if x1 <= x0 or y1 <= y0:
                continue
            xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            px, py = xs / res, ys / res
            (ax_, ay_), (bx_, by_), (cx_, cy_) = t_dst_f
            d = (by_ - cy_) * (ax_ - cx_) + (cx_ - bx_) * (ay_ - cy_)
            if abs(d) < 1e-12:
                continue
            l0 = ((by_ - cy_) * (px - cx_) + (cx_ - bx_) * (py - cy_)) / d
            l1 = ((cy_ - ay_) * (px - cx_) + (ax_ - cx_) * (py - cy_)) / d
            l2 = 1.0 - l0 - l1
            inside = (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
            # 到这条边的像素距离：对顶点 C 的重心权重 l_c
            lc = [l0, l1, l2][(ka + 2) % 3]
            dist_px = lc * h_px
            band = inside & (dist_px <= blend_px)
            if not band.any():
                continue
            for m in (l0, l1, l2):
                pass
            lm = np.stack([l0, l1, l2], -1)[band]
            p3 = (lm[:, :1] * pos[fa, 0] + lm[:, 1:2] * pos[fa, 1] + lm[:, 2:] * pos[fa, 2])
            ok = np.zeros(len(p3), bool)
            col = np.zeros((len(p3), 3), np.float32)
            for n in range(len(p3)):
                lb = _bary3(p3[n], pos[fb, 0], pos[fb, 1], pos[fb, 2])
                if lb is None:
                    continue
                lb = np.clip(lb, 0, 1)
                lb = lb / lb.sum()
                su = lb @ src_uv[fb]
                fx = np.clip(su[0] * w - 0.5, 0, w - 1)
                fy = np.clip(su[1] * h - 0.5, 0, h - 1)
                ix = int(np.floor(fx)); iy = int(np.floor(fy))
                tx, ty = fx - ix, fy - iy
                ix1 = min(ix + 1, w - 1); iy1 = min(iy + 1, h - 1)
                col[n] = ((1 - tx) * (1 - ty) * src_img[iy, ix] + tx * (1 - ty) * src_img[iy, ix1]
                          + (1 - tx) * ty * src_img[iy1, ix] + tx * ty * src_img[iy1, ix1])
                ok[n] = True
            gy = ys.astype(int)[band][ok]; gx = xs.astype(int)[band][ok]
            wt = (1.0 - dist_px[band][ok] / float(blend_px)) * max_w
            old = out[gy, gx]
            out[gy, gx] = (1 - wt)[:, None] * old + wt[:, None] * col[ok]
            filled += int(ok.sum())
    return out, filled

def _sample(img, su, sw, sh):
    fx = np.clip(su[0] * sw - 0.5, 0, sw - 1); fy = np.clip(su[1] * sh - 0.5, 0, sh - 1)
    ix, iy = int(np.floor(fx)), int(np.floor(fy)); tx, ty = fx - ix, fy - iy
    ix1, iy1 = min(ix + 1, sw - 1), min(iy + 1, sh - 1)
    return ((1 - tx) * (1 - ty) * img[iy, ix] + tx * (1 - ty) * img[iy, ix1]
            + (1 - tx) * ty * img[iy1, ix] + tx * ty * img[iy1, ix1])


def seam_step(img, dst_uv, pos, res, eps_px=0.5):
    """跨缝跳变：在每条被切开的 3D 边两侧各取一个 3D 点（离缝 eps 像素），
    各自经新 UV 采样后比色。这是「贴图里看到的那条线有多明显」的直接读数。"""
    chart = chart_ids_of_faces(dst_uv)
    def ekey(a, b):
        a, b = tuple(np.round(a, 6)), tuple(np.round(b, 6))
        return (a, b) if a <= b else (b, a)
    edge_faces = {}
    for fi in range(len(pos)):
        for k in range(3):
            edge_faces.setdefault(ekey(pos[fi, k], pos[fi, (k + 1) % 3]), []).append((fi, k))
    h, w = img.shape[:2]
    steps = []
    for key, holders in edge_faces.items():
        if len(holders) != 2:
            continue
        (i, ki), (j, kj) = holders
        if chart[i] == chart[j]:
            continue
        cols = []
        for (fi, k) in ((i, ki), (j, kj)):
            A, B, C = pos[fi, k], pos[fi, (k + 1) % 3], pos[fi, (k + 2) % 3]
            mid = 0.5 * (A + B)
            edge_len = np.linalg.norm(B - A)
            # eps 像素对应的世界距离：用该面里一条边的 UV→像素比例估
            t = dst_uv[fi]
            e_uv = t[(k + 1) % 3] - t[k]
            # 二维叉积手写：`np.cross` 对 (2,) 输入在 numpy 2 上直接 ValueError
            # （「Both input arrays must be 3-dimensional」），12-12 CI 因此 11/11 → ERROR。
            # 这里要的本来就是 |u×v| 的标量，摊开写没有信息损失，也不再依赖版本。
            f_uv = t[(k + 2) % 3] - t[k]
            h_uv = abs(e_uv[0] * f_uv[1] - e_uv[1] * f_uv[0]) / max(np.linalg.norm(e_uv), 1e-12)
            world_per_px = 1.0
            if h_uv > 1e-12:
                world_per_px = (np.linalg.norm(C - mid) / max(h_uv * res, 1e-9))
            d = C - mid; d = d / max(np.linalg.norm(d), 1e-12)
            p = mid + d * eps_px * world_per_px
            lb = _bary3(p, A, B, C)
            if lb is None:
                cols.append(None); continue
            lb = np.clip(lb, 0, 1); lb = lb / lb.sum()
            su = lb @ dst_uv[fi]
            cols.append(_sample(img, su, w, h))
        if cols[0] is None or cols[1] is None:
            continue
        steps.append(float(np.max(np.abs(cols[0] - cols[1]))) * 255.0)
    if not steps:
        return {"n": 0}
    a = np.array(steps)
    return {"n": len(a), "mean": float(a.mean()),
            "p99": float(np.percentile(a, 99)), "max": float(a.max())}

def gutter_taps(owner, mask, dist, rounds=1):
    """边界像素的 2×2 双线性取样有几次落在「自己岛以外」（含空白）——越小越不容易渗色。

    这是衡量 padding 好坏的硬指标：只要有一个 tap 出岛，缩小后的贴图就会把隔壁岛/背景混进来。
    """
    sel = mask & (dist <= rounds)
    if not sel.any():
        return {"n": 0}
    h, w = mask.shape
    gx, gy = np.meshgrid(np.arange(w), np.arange(h))
    ok = np.ones(mask.shape, bool)
    for dx in (0, 1):
        for dy in (0, 1):
            x = np.clip(gx + dx, 0, w - 1); y = np.clip(gy + dy, 0, h - 1)
            same = mask[y, x] & (owner[y, x] == owner)
            ok &= same
    bad = sel & (~ok)
    return {"n": int(sel.sum()), "bad": int(bad.sum()),
            "bad_frac": float(bad.sum()) / float(sel.sum())}


def tangent_frame_from_tri(p, uv):
    """由三角 3D 坐标 p(3,3) 与 UV 坐标 uv(3,2) 求切线基底 (T,B,N)。

    T=∂P/∂u 方向，N=几何面法线，B=N×T 并按 UV 手性翻转，使 (T,B,N) 与 UV 参数化一致；
    同一三角形换一套 UV 参数化（旋转/镜像）会得到对应旋转/镜像的基底，用于法线贴图跨 UV 变换。
    """
    p = np.asarray(p, float); uv = np.asarray(uv, float)
    e1 = p[1] - p[0]; e2 = p[2] - p[0]
    n = np.cross(e1, e2)
    ln = np.linalg.norm(n)
    if ln <= 1e-20:
        return None
    n = n / ln
    d1 = uv[1] - uv[0]; d2 = uv[2] - uv[0]
    det = float(d1[0] * d2[1] - d2[0] * d1[1])
    if abs(det) <= 1e-20:
        return None
    t_raw = (e1 * d2[1] - e2 * d1[1]) / det
    b_raw = (-e1 * d2[0] + e2 * d1[0]) / det
    lt = np.linalg.norm(t_raw)
    if lt <= 1e-20:
        return None
    T = t_raw - n * float(np.dot(n, t_raw))
    lT = np.linalg.norm(T)
    if lT <= 1e-20:
        return None
    T = T / lT
    B = np.cross(n, T)
    if float(np.dot(B, b_raw)) < 0:
        B = -B
    return T, B, n


def bake_tangent_normal_by_faces(P_tris, src_uv, dst_uv, src_img, res, pad_iters=8,
                                 return_diag=False):
    """切线空间法线贴图跨 UV 重烘：源 UV 法线 → 世界空间 → 目标 UV 切线空间。

    P_tris (m,3,3) 3D 三角坐标；src_uv/dst_uv (m,3,2) 与 P_tris 同序；
    src_img (h,w,3) 0..1 法线贴图（行 0=v≈0，RGB 编码 0.5+0.5n）。返回 (res,res,3) 与 mask。
    旋转、镜像、重参数化会改变目标切线基底；禁止像 basecolor 一样直接复制 RGB。
    """
    h, w = src_img.shape[:2]
    out = np.full((res, res, 3), 0.5, np.float32)
    mask = np.zeros((res, res), bool)
    chart = chart_ids_of_faces(dst_uv)
    owner = np.full((res, res), -1, np.int64)
    m = len(P_tris)
    if return_diag:
        face_id = np.full((res, res), -1, np.int32)
        bary = np.zeros((res, res, 3), np.float32)
        src_xy = np.zeros((res, res, 2), np.float32)
        frames_src = np.full((m, 3, 3), np.nan, np.float64)
        frames_dst = np.full((m, 3, 3), np.nan, np.float64)
        handedness = np.zeros(m, np.float64)
        uv_area_src = np.zeros(m, np.float64)
        uv_area_dst = np.zeros(m, np.float64)
    for ti, (t3, t_src, t_dst, cid) in enumerate(zip(P_tris, src_uv, dst_uv, chart)):
        fs = tangent_frame_from_tri(t3, t_src)
        ft = tangent_frame_from_tri(t3, t_dst)
        if return_diag:
            d_src = (t_src[1, 0]-t_src[0, 0])*(t_src[2, 1]-t_src[0, 1])-(t_src[2, 0]-t_src[0, 0])*(t_src[1, 1]-t_src[0, 1])
            d_dst = (t_dst[1, 0]-t_dst[0, 0])*(t_dst[2, 1]-t_dst[0, 1])-(t_dst[2, 0]-t_dst[0, 0])*(t_dst[1, 1]-t_dst[0, 1])
            handedness[ti] = 1.0 if d_src * d_dst > 0 else -1.0
            uv_area_src[ti] = 0.5 * abs(float(d_src))
            uv_area_dst[ti] = 0.5 * abs(float(d_dst))
            if fs is not None:
                frames_src[ti] = np.stack(fs, axis=0)
            if ft is not None:
                frames_dst[ti] = np.stack(ft, axis=0)
        if fs is None or ft is None:
            continue
        T_s, B_s, N = fs; T_t, B_t, _ = ft
        x0 = np.floor(t_dst[:, 0].min() * res).astype(int) - 1
        x1 = np.ceil(t_dst[:, 0].max() * res).astype(int) + 1
        y0 = np.floor(t_dst[:, 1].min() * res).astype(int) - 1
        y1 = np.ceil(t_dst[:, 1].max() * res).astype(int) + 1
        x0 = max(x0, 0); y0 = max(y0, 0); x1 = min(x1, res - 1); y1 = min(y1, res - 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        px = xs / res; py = ys / res
        (ax, ay), (bx, by), (cx, cy) = t_dst
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        l0 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
        l1 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
        l2 = 1.0 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not inside.any():
            continue
        sx = l0 * t_src[0, 0] + l1 * t_src[1, 0] + l2 * t_src[2, 0]
        sy = l0 * t_src[0, 1] + l1 * t_src[1, 1] + l2 * t_src[2, 1]
        fx = np.clip(sx * w - 0.5, 0, w - 1); fy = np.clip(sy * h - 0.5, 0, h - 1)
        ix = np.floor(fx).astype(int); iy = np.floor(fy).astype(int)
        tx = fx - ix; ty = fy - iy
        ix1 = np.minimum(ix + 1, w - 1); iy1 = np.minimum(iy + 1, h - 1)
        col = ((1 - tx)[..., None] * (1 - ty)[..., None] * src_img[iy, ix]
               + tx[..., None] * (1 - ty)[..., None] * src_img[iy, ix1]
               + (1 - tx)[..., None] * ty[..., None] * src_img[iy1, ix]
               + tx[..., None] * ty[..., None] * src_img[iy1, ix1])
        ns = col * 2.0 - 1.0
        nw = ns[..., 0:1] * T_s + ns[..., 1:2] * B_s + ns[..., 2:3] * N
        ln = np.linalg.norm(nw, axis=-1, keepdims=True)
        nw = nw / np.maximum(ln, 1e-12)
        nt = np.stack([np.einsum("ijk,k->ij", nw, T_t),
                       np.einsum("ijk,k->ij", nw, B_t),
                       np.einsum("ijk,k->ij", nw, N)], axis=-1)
        nt = nt / np.maximum(np.linalg.norm(nt, axis=-1, keepdims=True), 1e-12)
        enc = np.clip(nt * 0.5 + 0.5, 0.0, 1.0)
        gx = xs.astype(int); gy = ys.astype(int)
        out[gy[inside], gx[inside]] = enc[inside]
        mask[gy[inside], gx[inside]] = True
        owner[gy[inside], gx[inside]] = cid
        if return_diag:
            face_id[gy[inside], gx[inside]] = ti
            bary[gy[inside], gx[inside]] = np.stack([l0[inside], l1[inside], l2[inside]], axis=-1)
            src_xy[gy[inside], gx[inside]] = np.stack([sx[inside], sy[inside]], axis=-1)
    core = mask.copy()
    out, mask, owner = _grow(out, mask, owner, [(1, 0), (-1, 0), (0, 1), (0, -1)], pad_iters)
    if return_diag:
        return out, mask, {"owner": owner, "core": core,
                           "face_id": face_id, "bary": bary, "src_xy": src_xy,
                           "frames_src": frames_src, "frames_dst": frames_dst,
                           "handedness": handedness,
                           "uv_area_src": uv_area_src, "uv_area_dst": uv_area_dst,
                           "src_img_size": (int(w), int(h))}
    return out, mask
