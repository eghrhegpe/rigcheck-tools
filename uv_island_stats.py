"""UV 岛面积分布读数：逐岛面积、Top-N 覆盖率、唯一覆盖率栅格、布局 PNG。

用法:
  python -I uv_island_stats.py <obj> [--png out.png] [--json out.json] [--res 2048]

口径:
  - 岛 = UV 空间里 vt 坐标连通（vt 索引相同即同一岛），原始口径；
  - 面积 = 岛内三角形 UV 面积之和（重叠面积被重复计入，是"占地"不是"唯一覆盖"）；
  - unique_coverage = 栅格化后被覆盖的像素比例（唯一口径，反映真实利用率）；
  - topN_coverage = 面积最大的前 N 个岛覆盖的面积占所有岛面积的比例。
"""
import sys, json
from pathlib import Path
import numpy as np
from PIL import Image

argv = sys.argv[1:]
src = Path(argv[0])


def getopt(flag, default=None):
    return argv[argv.index(flag) + 1] if flag in argv else default


res = int(getopt("--res", "2048"))
png_out = getopt("--png")
json_out = getopt("--json")

# ---- 读 OBJ ----
vts = []
faces = []  # (i0,i1,i2) vt 索引
with src.open("r", encoding="utf-8", errors="replace") as f:
    for line in f:
        if line.startswith("vt "):
            p = line.split()
            vts.append((float(p[1]), float(p[2])))
        elif line.startswith("f "):
            idx = []
            for tok in line.split()[1:]:
                parts = tok.split("/")
                idx.append(int(parts[1]) - 1 if len(parts) > 1 and parts[1] else -1)
            for k in range(1, len(idx) - 1):
                faces.append((idx[0], idx[k], idx[k + 1]))

uv = np.array(vts, dtype=np.float64)
print(f"vt={len(vts)} faces={len(faces)}")

# ---- 岛（UV 空间连通分量，按 vt 索引）----
parent = list(range(len(vts)))


def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a


def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[rb] = ra


for a, b, c in faces:
    for x, y in ((a, b), (b, c), (c, a)):
        if x >= 0 and y >= 0:
            union(x, y)

roots = {}
for i in range(len(vts)):
    r = find(i)
    roots.setdefault(r, len(roots))
island_of = np.array([roots[find(i)] for i in range(len(vts))])

# ---- 逐岛面积 ----
area = np.zeros(len(roots))
tri_area = np.zeros(len(faces))
valid = []
for fi, (a, b, c) in enumerate(faces):
    if a < 0 or b < 0 or c < 0:
        continue
    p0, p1, p2 = uv[a], uv[b], uv[c]
    ar = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1]))
    tri_area[fi] = ar
    area[island_of[a]] += ar
    valid.append(fi)

order = np.argsort(-area)
total = area.sum()
top = {n: float(area[order[:n]].sum() / total) for n in (1, 5, 10, 20, 50, 100)}
big = int((area >= 0.02 * total).sum())          # ≥图集面积 2% 的岛
sizes = np.sort(area[area > 0])[::-1]

# ---- 唯一覆盖率（栅格化）----
u0, u1 = uv[:, 0].min(), uv[:, 0].max()
v0, v1 = uv[:, 1].min(), uv[:, 1].max()
su = (u1 - u0) or 1.0
sv = (v1 - v0) or 1.0
scale = res / max(su, sv)
W = int(su * scale) + 1
H = int(sv * scale) + 1
grid = np.zeros((H, W), dtype=bool)
if len(valid) > 400000:
    valid = valid[:400000]
for fi in valid:
    a, b, c = faces[fi]
    x = np.array([uv[a, 0], uv[b, 0], uv[c, 0]])
    y = np.array([uv[a, 1], uv[b, 1], uv[c, 1]])
    x = (x - u0) * scale
    y = (y - v0) * scale
    xmin, xmax = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), W - 1)
    ymin, ymax = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), H - 1)
    if xmax < xmin or ymax < ymin:
        continue
    xs = np.arange(xmin, xmax + 1) + 0.5
    ys = np.arange(ymin, ymax + 1) + 0.5
    X, Y = np.meshgrid(xs, ys)
    d = ((y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2]))
    if abs(d) < 1e-12:
        continue
    w0 = ((y[1] - y[2]) * (X - x[2]) + (x[2] - x[1]) * (Y - y[2])) / d
    w1 = ((y[2] - y[0]) * (X - x[2]) + (x[0] - x[2]) * (Y - y[2])) / d
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
    grid[ymin:ymax + 1, xmin:xmax + 1] |= inside
uniq = float(grid.mean())

# ---- 布局 PNG（按岛着色，大岛亮）----
if png_out:
    img = np.zeros((H, W, 3), dtype=np.uint8)
    rng = np.random.default_rng(7)
    colors = rng.integers(40, 255, size=(len(roots), 3), dtype=np.uint8)
    colors[np.argsort(-area)[:20]] = np.array([255, 90, 60], dtype=np.uint8)
    for fi in valid:
        a, b, c = faces[fi]
        x = np.array([uv[a, 0], uv[b, 0], uv[c, 0]])
        y = np.array([uv[a, 1], uv[b, 1], uv[c, 1]])
        x = (x - u0) * scale
        y = (y - v0) * scale
        xmin, xmax = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), W - 1)
        ymin, ymax = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), H - 1)
        if xmax < xmin or ymax < ymin:
            continue
        xs = np.arange(xmin, xmax + 1) + 0.5
        ys = np.arange(ymin, ymax + 1) + 0.5
        X, Y = np.meshgrid(xs, ys)
        d = ((y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2]))
        if abs(d) < 1e-12:
            continue
        w0 = ((y[1] - y[2]) * (X - x[2]) + (x[2] - x[1]) * (Y - y[2])) / d
        w1 = ((y[2] - y[0]) * (X - x[2]) + (x[0] - x[2]) * (Y - y[2])) / d
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        img[ymin:ymax + 1, xmin:xmax + 1][inside] = colors[island_of[a]]
    Image.fromarray(img).save(png_out)

res_d = {
    "file": src.name,
    "vt": len(vts),
    "faces": len(faces),
    "islands_raw": len(roots),
    "uv_total_area": float(total),
    "topN_coverage": top,
    "islands_ge_2pct": big,
    "largest_island_pct": float(sizes[0] / total) if len(sizes) else 0.0,
    "median_island_pct": float(np.median(sizes) / total) if len(sizes) else 0.0,
    "unique_coverage": uniq,
    "grid": [W, H],
}
print(json.dumps(res_d, ensure_ascii=False, indent=2))
if json_out:
    Path(json_out).write_text(json.dumps(res_d, ensure_ascii=False, indent=2), encoding="utf-8")
