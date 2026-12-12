"""拆法图谱出图：读 split_atlas.py 的 npz，四宫格并排（§二十.157）。

每格一种拆法，颜色=该拆法下的一个部件，标注编号；同一位置在四格里的颜色不同，
"这块在哪种拆法下是一体的"一眼可比。

用法:
  python3 split_atlas_plot.py <dump.npz> [--out x.png] [--min-n 300] [--label-cap 14]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import cli
import sys, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import colorsys

A = sys.argv[1:]
dump = A[0]


opt = cli.opt_in(A)


out = opt("--out", os.path.splitext(dump)[0] + ".png")
min_n = int(opt("--min-n", 300))
cap = int(opt("--label-cap", 14))

z = np.load(dump)
pos = z["pos"]
up, lat, dep = int(z["up"]), int(z["lat"]), int(z["dep"])

panels = [("p0", "M0 焊缝后连通壳（物理连体）"),
          ("p1", "M1 glb 原始连通壳（已按 UV 缝拆开）"),
          ("p2", "M2 UV 岛  core.uv_island"),
          ("p3", "M3 材质槽"),
          ("p4", "M4 距离带  |lat-clat|/H")]

fig, axs = plt.subplots(2, 3, figsize=(19.5, 13.2))
axs = axs.ravel()
for ax, (pk, ttl) in zip(axs[:5], panels):
    lab = z[pk + "_labels"].astype(np.int32)
    ids = [str(x) for x in z[pk + "_ids"]]
    sizes = {k: int((lab == k).sum()) for k in range(len(ids))}
    show = sorted([k for k in sizes if sizes[k] >= min_n], key=lambda k: -sizes[k])[:cap]
    ax.scatter(pos[:, lat], pos[:, up], s=0.3, c="#dcdce2", linewidths=0, rasterized=True, zorder=1)
    for j, k in enumerate(show):
        m = lab == k
        h = (j * 0.618033988749895) % 1.0
        c = colorsys.hsv_to_rgb(h, 0.66, 0.92)
        ax.scatter(pos[m, lat], pos[m, up], s=1.2, c=[c], linewidths=0, rasterized=True, zorder=2)
        cx, cy = pos[m, lat].mean(), pos[m, up].mean()
        ax.annotate("%s\n%d" % (ids[k], sizes[k]), (cx, cy), fontsize=6.2,
                    ha="center", va="center", color="#111", zorder=5,
                    bbox=dict(boxstyle="round,pad=0.12", fc="w", ec="none", alpha=0.76))
    ax.set_aspect("equal")
    ax.set_title("%s   parts=%d" % (ttl, len(ids)), fontsize=9.5)
    ax.grid(alpha=0.12, lw=0.4)
    ax.tick_params(labelsize=7)

axs[-1].axis("off")
_lines = ["同一件不同拆法：",
          "M0 焊接后仍连在一起 → 只能靠 M2 切开",
          "M1 因导出复制顶点而虚假拆开",
          "M3 单槽 = 无信息",
          "M4 只表示沿臂轴横切位置"]
axs[-1].text(0.02, 0.5, "\n".join(_lines), fontsize=10, va="center", family="sans-serif")

fig.suptitle("%s  |  %d verts  |  同一位置跨格比色：一体的部件在哪一格被切开"
             % (os.path.basename(dump), len(pos)), fontsize=11)
fig.tight_layout()
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
fig.savefig(out, dpi=125)
print("PLOT " + out)
