"""case_c_cyl：合成裸腿基线（无骨架、无 IK、纯解析 LBS），验「测地参数 vs 绝对 z」谁更稳。

两个几何：直筒（z 与测地近似等价）和弯筒（沿高度向 +x 弯 70mm，模拟靴筒/小腿弯曲）。
两套权重：f(z) 与 f(s)，同一 tanh 形（zc/bw 相同）。变形：foot 骨绕踝关节旋转 25°，
LBS 混合；量所有边的 l1/l0 最大值与 p99。全程 numpy，不依赖 Blender/骨架/材质。
用法：python3 case_c_cyl.py [--zc 20 --bw 140 --ang 25]
输出：图 case_c_map.png + 终端 CASE_C json
"""
import json

import numpy as np

NZ, NT, R = 90, 40, 40.0
H, ANKLE = 260.0, 45.0
BEND = 70.0
ZC, BW = 20.0, 140.0
ANG = 25.0


def build(bend, tilt=0.0):
    z = np.linspace(0, H, NZ + 1)
    th = np.linspace(0, 2 * np.pi, NT, endpoint=False)
    Z, T = np.meshgrid(z, th, indexing="ij")
    xoff = bend * (Z / H) ** 2 + tilt * (Z / H)
    X = R * np.cos(T) + xoff
    Y = R * np.sin(T)
    V = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    F = []
    for i in range(NZ):
        for j in range(NT):
            a = i * NT + j
            b = i * NT + (j + 1) % NT
            c = (i + 1) * NT + j
            d = (i + 1) * NT + (j + 1) % NT
            F.append((a, b, d)); F.append((a, d, c))
    return V, np.array(F)


def edges_of(V, F):
    e = set()
    for f in F:
        for k in range(3):
            a, b = f[k], f[(k + 1) % 3]
            e.add((min(a, b), max(a, b)))
    return np.array(sorted(e))


def weights_z(V, zc=ZC, bw=BW):
    z = V[:, 2]
    s0, sg0 = 5.0, 0.5 * (1 + np.tanh((5.0 - zc) / bw))
    s = 0.5 * (1 + np.tanh((z - zc) / bw))
    f = 1 - np.clip((s - sg0) / max(1 - sg0, 1e-9), 0, 1)
    return np.where(z < 5.0, 1.0, f)


def weights_geo(V, E, zc=ZC, bw=BW):
    import heapq
    n = len(V)
    adj = [[] for _ in range(n)]
    for a, b in E:
        d = float(np.linalg.norm(V[a] - V[b]))
        adj[a].append((b, d)); adj[b].append((a, d))
    # 种子：踝环附近（最近 z）
    dz = np.abs(V[:, 2] - ANKLE)
    seeds = np.where(dz < dz.min() + 2.0)[0]
    dist = np.full(n, np.inf); pq = []
    for s in seeds:
        dist[s] = 0.0; heapq.heappush(pq, (0.0, int(s)))
    while pq:
        d0, v = heapq.heappop(pq)
        if d0 > dist[v]:
            continue
        for w, wt in adj[v]:
            nd = d0 + wt
            if nd < dist[w]:
                dist[w] = nd; heapq.heappush(pq, (nd, w))
    s = dist                             # 已是 mm
    s0 = 5.0
    sg0 = 0.5 * (1 + np.tanh((s0 - zc) / bw))
    sg = 0.5 * (1 + np.tanh((s - zc) / bw))
    f = 1 - np.clip((sg - sg0) / max(1 - sg0, 1e-9), 0, 1)
    return np.where(s < 5.0, 1.0, f)       # 踝下 5mm 内恒 1，避免踝口台阶


def deform(V, w, ang=ANG):
    """foot 绕踝关节（x 轴）旋转，与 shin 做 LBS 混合。"""
    a = np.radians(ang)
    R3 = np.array([[1, 0, 0],
                   [0, np.cos(a), -np.sin(a)],
                   [0, np.sin(a), np.cos(a)]])
    piv = np.array([0.0, 0.0, ANKLE])
    Pf = (V - piv) @ R3.T + piv
    return w[:, None] * Pf + (1 - w[:, None]) * V


def strain(V, V2, E):
    l0 = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
    l1 = np.linalg.norm(V2[E[:, 0]] - V2[E[:, 1]], axis=1)
    inc = (l1 - l0)                        # 顶点坐标已是 mm
    return inc, l0


res = {}
meshes = {}
for name, bend, tilt in (("直筒", 0.0, 0.0), ("弯筒", BEND, 0.0), ("斜筒", 0.0, 60.0)):
    V, F = build(bend, tilt)
    E = edges_of(V, F)
    for wname, w in (("z 参数", weights_z(V)), ("测地参数", weights_geo(V, E))):
        V2 = deform(V, w)
        inc, l0 = strain(V, V2, E)
        sel = l0 > 1.0
        key = f"{name}|{wname}"
        res[key] = dict(max=round(float(inc[sel].max()), 3),
                        p99=round(float(np.percentile(inc[sel], 99)), 3))
        meshes[key] = (V, V2, inc, E)
        print("CASE_ROW", json.dumps({"geo": name, "w": wname, **res[key]}, ensure_ascii=False))

print("CASE_C", json.dumps(res, ensure_ascii=False))

# 图：2×2 变形网格 + 应变着色 + 柱图
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection

plt.rcParams["font.family"] = "Noto Serif CJK SC"
plt.rcParams["axes.unicode_minus"] = False
fig = plt.figure(figsize=(13.6, 9.0), dpi=165)
gs = fig.add_gridspec(3, 3, width_ratios=[1, 1, 1.0], hspace=0.42, wspace=0.12)
for k, (key, (V, V2, inc, E)) in enumerate(meshes.items()):
    r, c = k // 2, k % 2
    ax = fig.add_subplot(gs[r, c])
    segs = np.stack([V2[E[:, 0]][:, [0, 2]], V2[E[:, 1]][:, [0, 2]]], axis=1)
    cmap = plt.get_cmap("coolwarm")
    vmax = 0.6
    cols = [cmap(min(1.0, max(0.0, (v + 0.5) / vmax))) for v in inc]
    ax.add_collection(PolyCollection(segs, facecolors=cols, edgecolors=cols, linewidths=0.7))
    ax.set_xlim(-110, 150); ax.set_ylim(-10, H + 15)
    ax.set_aspect("equal")
    ax.set_title(f"{key}  max {res[key]['max']:.2f} / p99 {res[key]['p99']:.2f}", fontsize=10.5, fontweight="bold", pad=3)
    if c == 0:
        ax.set_ylabel("z (mm)", fontsize=9)
    if k >= 4:
        ax.set_xlabel("x (mm)", fontsize=9)
    ax.tick_params(labelsize=8)

ax = fig.add_subplot(gs[:, 2])
keys = list(res)
vals = [res[k]["max"] for k in keys]
p99 = [res[k]["p99"] for k in keys]
y = np.arange(len(keys))
b1 = ax.barh(y, vals, color=["#9aa7b1", "#1f77b4", "#9aa7b1", "#1f77b4"], height=0.55)
for i, (v, p) in enumerate(zip(vals, p99)):
    ax.text(v + 0.06, i, f"{v:.2f} (p99 {p:.2f})", va="center", fontsize=10)
ax.set_yticks(y); ax.set_yticklabels(keys, fontsize=10.5)
ax.invert_yaxis()
ax.set_xlim(0, max(vals) * 1.45)
ax.set_xlabel("抬脚 25° 的 abs inc 最大值 (mm)", fontsize=10)
ax.set_title("三种几何 × 两种参数化", fontsize=11.5, fontweight="bold")
ax.grid(axis="x", color="#efefef"); ax.set_axisbelow(True)
for s in ("top", "right"): ax.spines[s].set_visible(False)
fig.text(0.012, 0.008, "合成圆柱裸腿（无骨架、无 IK、解析 LBS）：蓝=测地参数，灰=绝对 z 参数；角度 25°、zc20/bw140。",
         fontsize=9.6, color="#555")
fig.savefig("/home/user/Doubao/chats/38459372254894594/case_c_map.png", bbox_inches="tight", facecolor="white")
print("SAVED case_c_map.png")
