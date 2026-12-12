#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""U1d 装配审计单绘制（纯 python3 + matplotlib，不依赖 bpy）
输入：<out-json>.rings.json（part_join.py 导出）+ <out-json>
"""
import json
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys  # noqa: E402
from rigcheck_util import read_json  # noqa: E402

def draw_audit(png, all_edges, bridge_edges, ring_marks, seam_mm, table_rows, verdict, note, xr, zr, n_faces=0):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Rectangle
    from matplotlib import font_manager

    for fam in ("Noto Serif CJK SC", "Noto Sans CJK SC", "AR PL UMing TW"):
        try:
            font_manager.findfont(fam, fallback_to_default=False)
            plt.rcParams["font.family"] = fam
            break
        except (ValueError, OSError):   # 该字体没装就试下一个（findfont 的既有语义）
            continue
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15.4, 9.0), dpi=110)
    gs = fig.add_gridspec(2, 3, height_ratios=[1.25, 1], hspace=0.22, wspace=0.17,
                          width_ratios=[1, 1, 1])
    axA, axB, axC = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[0, 2])
    axD = fig.add_subplot(gs[1, :])
    axD.axis("off")

    segs = [[(e[0], e[1]), (e[2], e[3])] for e in all_edges]

    def frame(ax, title, extra_bridge=None):
        ax.add_collection(LineCollection(segs, colors="#4a4a4a", linewidths=0.22, alpha=0.45))
        if extra_bridge:
            bs = [[(e[0], e[1]), (e[2], e[3])] for e in extra_bridge]
            ax.add_collection(LineCollection(bs, colors="#2e7d32", linewidths=1.4, alpha=0.9))
        for pts, color, lab in ring_marks:
            xs = [p[0] for p in pts] + [pts[0][0]]
            zs = [p[1] for p in pts] + [pts[0][1]]
            ax.plot(xs, zs, color=color, lw=1.7)
            cx = sum(p[0] for p in pts) / len(pts)
            cz = sum(p[1] for p in pts) / len(pts)
            ax.plot([cx], [cz], marker="o", ms=4, color=color, zorder=6)
            ax.annotate(lab, (cx, cz), textcoords="offset points", xytext=(7, 7),
                        fontsize=6.2, color=color,
                        bbox=dict(fc="white", ec="none", alpha=0.82, pad=1.2))
        ax.set_xlim(*xr)
        ax.set_ylim(*zr)
        ax.set_aspect("equal")
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("X (m)", fontsize=7)
        ax.set_ylabel("Z (m)", fontsize=7)
        ax.tick_params(labelsize=6)
        ax.grid(alpha=0.25, lw=0.4)

    frame(axA, "A | 装配前：开口环定位（蓝=头侧 / 红=身侧）")
    frame(axB, f"B | 装配后：桥接面（绿），共 {n_faces or len(bridge_edges)} 个面", bridge_edges)

    if seam_mm:
        axC.hist(seam_mm, bins=24, color="#7cb342", edgecolor="#33691e", linewidth=0.5)
        mean = sum(seam_mm) / len(seam_mm)
        axC.axvline(mean, color="#1e88e5", lw=1.2, label=f"均值 {mean:.1f} mm")
        axC.axvline(max(seam_mm), color="#c62828", lw=1.2, ls="--", label=f"最大 {max(seam_mm):.1f} mm")
        axC.legend(fontsize=6.3, loc="upper right")
    axC.set_title("C | 桥接边长分布（mm）", fontsize=9)
    axC.set_xlabel("边长 (mm)", fontsize=7)
    axC.set_ylabel("面数", fontsize=7)
    axC.tick_params(labelsize=6)
    axC.grid(alpha=0.3, lw=0.4)

    col = [0.02, 0.30, 0.52, 0.72]
    y = 0.98
    for h, x in zip(("指标", "读数", "判据", "判定"), col):
        axD.text(x, y, h, fontsize=8.4, weight="bold", transform=axD.transAxes)
    axD.plot([0.01, 0.99], [y - 0.025, y - 0.025], color="#333", lw=0.8, transform=axD.transAxes)
    y -= 0.10
    for name, val, crit, vd in table_rows:
        color = "#c62828" if vd.startswith("FAIL") else ("#ef6c00" if vd.startswith("WARN") else
                                                        ("#2e7d32" if vd.startswith("PASS") else "#333"))
        axD.text(col[0], y, name, fontsize=7.4, transform=axD.transAxes)
        axD.text(col[1], y, str(val), fontsize=7.4, transform=axD.transAxes)
        axD.text(col[2], y, crit, fontsize=7.0, color="#555", transform=axD.transAxes)
        axD.text(col[3], y, vd, fontsize=7.4, color=color, weight="bold", transform=axD.transAxes)
        y -= 0.077
    ok = verdict.startswith("PASS")
    axD.add_patch(Rectangle((0.01, max(0.0, y - 0.05)), 0.97, 0.12, transform=axD.transAxes,
                            fc="#fff8e1" if ok else "#ffebee", ec="#ffb300" if ok else "#c62828"))
    axD.text(0.03, max(0.03, y - 0.005), f"结论：{verdict} · {note}", fontsize=8.2,
             transform=axD.transAxes)

    fig.suptitle("分件装配审计单（U1d）｜ part_join.py", fontsize=12.5, x=0.02, ha="left")
    fig.text(0.02, 0.015,
             "口径：环=仅被 1 面使用的边构成的开口环；配对=中心距/(r1+r2) + 周长比 + 法向反向；"
             "桥接只用已有顶点、不新增点；非流形=被 >2 面共用；位移与缩放须在装配前由 U1c 定稿。",
             fontsize=6.2, color="#555")
    fig.savefig(png, bbox_inches="tight")
    plt.close(fig)




def main():
    side = read_json(sys.argv[1])
    metrics = read_json(sys.argv[2]) if len(sys.argv) > 2 else side["metrics"]
    out = sys.argv[3] if len(sys.argv) > 3 else sys.argv[1].replace(".rings.json", "_audit.png")
    rows = side["table_rows"]
    verdict = side["verdict"]
    draw_audit(out,
               [tuple(e) for e in side["all_edges"]],
               [tuple(e) for e in side["bridge_edges"]],
               side["ring_marks"],
               side["seam_mm"], rows, verdict, side["note"],
               tuple(side["xr"]), tuple(side["zr"]), side.get("bridge_faces", 0))
    print("sheet ->", out)


if __name__ == "__main__":
    main()
