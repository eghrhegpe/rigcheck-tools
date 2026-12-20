# -*- coding: utf-8 -*-
"""body_skin_classify.py — 按 albedo 贴图把面分成「皮肤 / 布料」，再用连通块找裸臂与手。

为什么要有（2026-12-06）：
  这批 Tripo 资产一件多壳、材质只有一个 `tripo_mat_*`，几何上分不出「手臂」和「垂下来的袖子」。
  丛雨私服的袖子是**长振袖**：袖件中轴从肩一路垂到腰，再折回手臂——按袖子取臂轴，手骨必然
  落在胸口（截图 `.work/shots/fit/hand_zoom_front.png`）。但贴图里皮肤和布料颜色差得很远，
  皮肤面连成的块正好是「裸臂 + 手」，比几何启发式可靠。

做法：
  1. 每面取 UV 质心 → 采样 albedo 像素 → `is_skin()` 判皮/布（规则很粗，但 2K 贴图够用）。
  2. 皮肤面中心按 6 mm 网格并查集做连通块；块按面数/高度筛出「裸臂条」。
  3. 条上 PCA 主轴 → 近肩端、远端；沿轴分桶量「侧向半径」，**最细的桶 = 腕**（手是团，腕是腰）。

口径边界：
  - 贴图若是纯色/低对比（例如白模、单色布料），`is_skin()` 会整片判错 —— 调用方要检查块面数。
  - 网格并查集按面中心聚类，隔着 6 mm 的裂缝也会被并上；两臂交叉贴在一起时会粘成一块，
    此时按 x 符号切不开，宁可退回袖壳方案（返回 None），不要瞎猜。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导：仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
import numpy as np

# 皮肤判定：红通道高、红明显大于绿、亮度不太低、有一定饱和度
SKIN_MIN_R = 0.35
SKIN_MIN_RG = 0.045
SKIN_MIN_MX = 0.42
SKIN_MIN_SAT = 0.10
CLUSTER_CELL = 0.006        # 连通块网格边长（米）
STRIP_MIN_FACES = 100       # 裸臂条至少这么多面
STRIP_MAX_FACES = 900
STRIP_Z = (0.60, 0.85)      # 这片资产裸臂所在高度带（1 m 身高）


def is_skin(rgb):
    """一个像素是不是皮肤色。"""
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])
    mx, mn = max(r, g, b), min(r, g, b)
    sat = (mx - mn) / max(mx, 1e-6)
    return (r > SKIN_MIN_R and r > g + SKIN_MIN_RG and g >= b - 0.02
            and sat > SKIN_MIN_SAT and mx > SKIN_MIN_MX)


def sample(pixels, W, H, uv):
    """pixels: (H,W,4) 由下往上；uv: (u,v) 0–1。返回 RGB。"""
    x = int((uv[0] % 1.0) * (W - 1))
    y = int((uv[1] % 1.0) * (H - 1))
    return pixels[y, x, :3]


def cluster(points, cell=CLUSTER_CELL, neighbours=True):
    """网格哈希 + 并查集：返回 list[np.ndarray]，每个是 points 下标的数组。"""
    P = np.asarray(points, dtype=float)
    if len(P) == 0:
        return []
    key = np.floor(P / cell).astype(np.int64)
    par = list(range(len(P)))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    index = {}
    for i, k in enumerate(key):
        index.setdefault((int(k[0]), int(k[1]), int(k[2])), []).append(i)
    offs = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)] if neighbours else [(0, 0, 0)]
    for i, k in enumerate(key):
        for d in offs:
            for j in index.get((int(k[0]) + d[0], int(k[1]) + d[1], int(k[2]) + d[2]), ()):
                if j > i:
                    a, b = find(i), find(j)
                    if a != b:
                        par[a] = b
    groups = {}
    for i in range(len(P)):
        groups.setdefault(find(i), []).append(i)
    return [np.array(v) for v in groups.values()]


def strip_axis(P):
    """PCA：返回 (center, axis, p0, p1)，p0/p1 为轴向两端点。"""
    P = np.asarray(P, dtype=float)
    c = P.mean(0)
    X = P - c
    axis = np.linalg.svd(X, full_matrices=False)[2][0]
    pr = X @ axis
    return c, axis, c + axis * pr.min(), c + axis * pr.max()


def profile(P, axis, p0, bins=12):
    """沿轴分桶，返回 [(t, 侧向半径)]，t 为 0–1 归一化轴向位置。"""
    P = np.asarray(P, dtype=float)
    d = P - p0
    t = d @ axis
    span = max(t.max(), 1e-9)
    rad = np.linalg.norm(d - np.outer(t, axis), axis=1)
    out = []
    for i in range(bins):
        lo, hi = span * i / bins, span * (i + 1) / bins
        m = (t >= lo) & (t < hi)
        if m.sum() >= 5:
            out.append(((i + 0.5) / bins, float(np.median(rad[m]))))
    return out


def wrist_t(P, axis, p0, bins=12, lo=0.45, hi=0.92):
    """腕 = 远端区间里侧向半径最小的桶，返回归一化轴向位置；定位失败给 None。"""
    prof = [(t, r) for t, r in profile(P, axis, p0, bins) if lo <= t <= hi]
    if len(prof) < 3:
        return None
    t, r = min(prof, key=lambda x: x[1])
    best = max(rr for _, rr in prof)
    if r > 0.85 * best:          # 没有明显的「细腰」，说明这块不是臂
        return None
    return float(t)


def arm_strips(points, faces_ok=None):
    """从皮肤面中心里挑出「裸臂条」：面数/高度带过滤后按面数排序。"""
    out = []
    for idx in cluster(points):
        c = np.asarray(points)[idx].mean(0)
        if not (STRIP_MIN_FACES <= len(idx) <= STRIP_MAX_FACES):
            continue
        if not (STRIP_Z[0] <= c[2] <= STRIP_Z[1]):
            continue
        out.append(idx)
    out.sort(key=len, reverse=True)
    return out


# ---------------- bpy 侧 ----------------

def blob_points(objs, image, report=None):
    """把一批物体里判成皮肤的面的世界中心收集起来。"""
    W, H = image.size
    px = np.array(image.pixels[:], dtype=np.float32).reshape(H, W, 4)
    pts = []
    for o in objs:
        if o is None or o.type != "MESH" or not o.data.uv_layers.active:
            continue
        me = o.data
        uv = me.uv_layers.active.data
        mw = o.matrix_world
        for p in me.polygons:
            u = v = 0.0
            n = 0
            for li in p.loop_indices:
                a = uv[li].uv
                u += a.x
                v += a.y
                n += 1
            if not n:
                continue
            if is_skin(sample(px, W, H, (u / n, v / n))):
                pts.append((mw @ p.center)[:])
    if report is not None:
        report["skin_faces"] = len(pts)
    return np.array(pts) if pts else np.zeros((0, 3))
