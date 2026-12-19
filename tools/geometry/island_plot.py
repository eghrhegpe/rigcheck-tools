"""UV 岛级点选图（§二十.156）：读 island_pick.py 的 npz，出带编号的双视图。

为什么单独一个脚本：matplotlib 不在 Blender 自带 Python 里，所以"算"和"画"分开。
这里只用系统 python3 + numpy/matplotlib，不依赖 bpy。

用法:
  python3 island_plot.py <dump.npz> [--out x.png] [--meta islands.json]
                         [--sleeve L05,R07] [--hand L02,L03,R02,R03]
"""
from core import cli
import sys, json, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import colorsys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402


def main():
    A = sys.argv[1:]
    dump = A[0]


    opt = cli.opt_in(A)


    out = opt("--out", os.path.splitext(dump)[0] + ".png")
    meta_p = opt("--meta")
    sel_s = (opt("--sleeve") or "").upper().split(",") if opt("--sleeve") else []
    sel_h = (opt("--hand") or "").upper().split(",") if opt("--hand") else []

    z = np.load(dump)
    pos, per, ids = z["pos"], z["per"], [str(x) for x in z["ids"]]
    up, lat, dep = int(z["up"]), int(z["lat"]), int(z["dep"])
    lo, H, min_n = float(z["lo"]), float(z["H"]), int(z["min_n"])

    meta = {}
    if meta_p:
        m = read_json(meta_p)
        meta = {it["id"]: it for it in m["items"]}
        guess = set(m.get("guess_sleeve", [])) | set(m.get("guess_hand", []))

    n_isl = [int((per == k).sum()) for k in range(len(ids))]
    cen = np.array([[pos[per == k][:, lat].mean(), pos[per == k][:, dep].mean()] for k in range(len(ids))])
    vmid = np.array([lo + H * ((pos[per == k][:, up].min() + pos[per == k][:, up].max()) / 2) for k in range(len(ids))])

    show = [k for k in range(len(ids)) if n_isl[k] >= min_n or ids[k] in sel_s or ids[k] in sel_h]
    # 选定岛强制高亮，其余按色轮分配
    color = {}
    for j, k in enumerate(show):
        if sel_s and ids[k] in sel_s:
            color[k] = (0.16, 0.72, 0.32)
        elif sel_h and ids[k] in sel_h:
            color[k] = (0.95, 0.72, 0.10)
        else:
            h = (j * 0.618033988749895) % 1.0
            color[k] = colorsys.hsv_to_rgb(h, 0.62, 0.90)

    fig, axs = plt.subplots(1, 2, figsize=(15.5, 8.6))
    panels = [(lat, up, "front  (lat x up)"), (lat, dep, "top  (lat x dep)")]
    for ax, (ix, iy, ttl) in zip(axs, panels):
        ax.scatter(pos[:, ix], pos[:, iy], s=0.35, c="#d2d2d8", linewidths=0, rasterized=True, zorder=1)
        for k in show:
            m = per == k
            ax.scatter(pos[m, ix], pos[m, iy], s=1.1, c=[color[k]], linewidths=0, rasterized=True, zorder=2)
        for k in show:
            tag = ids[k]
            role = (meta.get(tag) or {}).get("role", "")
            lab = ("%s %s" % (tag, role.strip("?"))) if role else tag
            y = vmid[k] if iy == up else cen[k, 1]
            ax.annotate(lab, (cen[k, 0], y), fontsize=6.4, ha="center", va="center",
                        color="#111", zorder=5,
                        bbox=dict(boxstyle="round,pad=0.14", fc="w", ec="none", alpha=0.78))
        ax.set_aspect("equal")
        ax.set_title(ttl, fontsize=9)
        ax.grid(alpha=0.12, lw=0.4)
        ax.tick_params(labelsize=7)

    sub = "%d islands · labeled n>=%d" % (len(ids), min_n)
    if sel_s:
        sub += " · sleeve=%s" % ",".join(sel_s)
    if sel_h:
        sub += " · hand=%s" % ",".join(sel_h)
    fig.suptitle(os.path.basename(dump) + "  |  " + sub, fontsize=10)
    fig.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    fig.savefig(out, dpi=140)
    print("PLOT " + out)


if __name__ == "__main__":
    main()
